from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from ..auth import ROLES, create_session, current_user, destroy_session, hash_password, require, verify_password
from ..db import db
from ..events import emit
from ..utils import clean, now, oid

router = APIRouter(prefix="/api", tags=["Autentifikacija ir naudotojai"])


class LoginIn(BaseModel):
    username: str
    password: str


class UserIn(BaseModel):
    username: str = Field(min_length=3)
    password: str = Field(min_length=6)
    full_name: str
    role: str
    employee_id: str | None = None


def public_user(u: dict) -> dict:
    u = clean(u)
    u.pop("password_hash", None)
    return u


@router.post("/auth/login", summary="Prisijungti (sukuria sesiją Redis)")
async def login(body: LoginIn):
    user = await db.users.find_one({"username": body.username})
    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(401, "Neteisingas naudotojo vardas arba slaptažodis")
    token = await create_session(user)
    await db.users.update_one({"_id": user["_id"]}, {"$set": {"last_login": now()}})
    await emit("staff_events", {"ts": now(), "employee_id": str(user.get("employee_id") or ""),
                                "employee_name": user.get("full_name"), "event": "login",
                                "position": user["role"]})
    return {"token": token, "user": public_user(user)}


@router.post("/auth/logout", summary="Atsijungti (ištrina sesiją)")
async def logout(user: dict = Depends(current_user)):
    await destroy_session(user["token"])
    return {"ok": True}


@router.get("/auth/me", summary="Prisijungęs naudotojas")
async def me(user: dict = Depends(current_user)):
    return {k: v for k, v in user.items() if k != "token"}


@router.get("/users", summary="Sistemos naudotojų sąrašas")
async def list_users(_=Depends(require())):
    return [public_user(u) async for u in db.users.find().sort("username")]


@router.post("/users", status_code=201, summary="Sukurti naudotoją")
async def create_user(body: UserIn, _=Depends(require())):
    if body.role not in ROLES:
        raise HTTPException(400, f"Rolė turi būti viena iš: {', '.join(ROLES)}")
    doc = {
        "username": body.username, "full_name": body.full_name, "role": body.role,
        "password_hash": hash_password(body.password),
        "employee_id": oid(body.employee_id) if body.employee_id else None,
        "created_at": now(),
    }
    try:
        res = await db.users.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(409, "Toks naudotojo vardas jau egzistuoja")
    doc["_id"] = res.inserted_id
    return public_user(doc)
