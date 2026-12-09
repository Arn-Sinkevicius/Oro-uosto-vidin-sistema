"""Autentifikacija: slaptažodžių maišos ir sesijos Redis duomenų bazėje."""
import hashlib
import hmac
import os
import secrets

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import config
from .db import redis

ROLES = ["admin", "dispatcher", "hr", "retail", "analyst"]

bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 100_000)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    salt_hex, digest_hex = stored.split("$")
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 100_000)
    return hmac.compare_digest(digest.hex(), digest_hex)


async def create_session(user: dict) -> str:
    token = secrets.token_urlsafe(32)
    key = f"session:{token}"
    await redis.hset(key, mapping={
        "user_id": str(user["_id"]),
        "username": user["username"],
        "role": user["role"],
        "full_name": user.get("full_name", ""),
        "employee_id": str(user.get("employee_id") or ""),
    })
    await redis.expire(key, config.SESSION_TTL)
    return token


async def destroy_session(token: str):
    await redis.delete(f"session:{token}")


async def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    if creds is None:
        raise HTTPException(401, "Reikia prisijungti")
    key = f"session:{creds.credentials}"
    session = await redis.hgetall(key)
    if not session:
        raise HTTPException(401, "Sesija negalioja arba baigėsi")
    await redis.expire(key, config.SESSION_TTL)  # slankusis galiojimas
    session["token"] = creds.credentials
    return session


def require(*roles: str):
    """Priklausomybė, leidžianti tik nurodytas roles (admin leidžiama visada)."""
    async def checker(user: dict = Depends(current_user)) -> dict:
        if user["role"] != "admin" and user["role"] not in roles:
            raise HTTPException(403, "Neturite teisių šiam veiksmui")
        return user
    return checker
