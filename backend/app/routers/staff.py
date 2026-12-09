"""Darbuotojai, sertifikatai, pamainos."""
import re
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from .. import config
from ..auth import current_user, require
from ..cache import cached, invalidate, make_key
from ..db import db
from ..events import emit
from ..utils import clean, day_range, get_or_404, naive_utc, now, oid

router = APIRouter(prefix="/api")
hr = require("hr")

DEPARTMENTS = ["flight_crew", "ground_handling", "operations", "security", "retail", "administration"]
CERT_TYPES = ["ATPL", "CPL", "CABIN_CREW", "RAMP_SAFETY", "PASSENGER_SERVICE",
              "SECURITY_SCREENING", "DANGEROUS_GOODS", "FIRST_AID"]


class EmployerIn(BaseModel):
    type: str = Field("airport", pattern="^(airport|airline|shop)$")
    id: str | None = None
    name: str = "Oro uostas"


class EmployeeIn(BaseModel):
    first_name: str
    last_name: str
    birth_date: date
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    phone: str = ""
    department: str
    position: str
    employer: EmployerIn = EmployerIn()
    hired_at: date | None = None


class CertificationIn(BaseModel):
    type: str
    number: str
    issued_at: date
    expires_at: date


class ShiftIn(BaseModel):
    employee_id: str
    start: datetime
    end: datetime
    location: str = Field(description="Pvz. T1 saugumo patikra, Peronas, Vartai A3")


def _dt(d: date) -> datetime:
    return datetime(d.year, d.month, d.day)


# ---------------- Darbuotojai ----------------
@router.get("/employees", tags=["Darbuotojai"], summary="Darbuotojų paieška ir sąrašas")
async def list_employees(q: str | None = None, department: str | None = None, position: str | None = None,
                         status: str = "active", limit: int = 100, skip: int = 0, _=Depends(current_user)):
    query: dict = {"status": status} if status else {}
    if department:
        query["department"] = department
    if position:
        query["position"] = position
    if q:
        # kiekvienas žodis turi atitikti vardą, pavardę, el. paštą, pareigas arba darbdavį
        query["$and"] = [{"$or": [{f: {"$regex": re.escape(w), "$options": "i"}}
                                  for f in ("first_name", "last_name", "email", "position", "employer.name")]}
                         for w in q.split()]
    total = await db.employees.count_documents(query)
    rows = await db.employees.find(query).sort([("last_name", 1), ("first_name", 1)]) \
        .skip(skip).limit(min(limit, 500)).to_list()
    return {"total": total, "items": clean(rows)}


@router.post("/employees", tags=["Darbuotojai"], status_code=201, summary="Įdarbinti darbuotoją")
async def create_employee(body: EmployeeIn, _=Depends(hr)):
    if body.department not in DEPARTMENTS:
        raise HTTPException(400, f"Skyrius turi būti vienas iš: {', '.join(DEPARTMENTS)}")
    doc = body.model_dump() | {
        "birth_date": _dt(body.birth_date), "hired_at": _dt(body.hired_at or date.today()),
        "email": body.email.lower(), "status": "active", "certifications": [], "created_at": now(),
    }
    if body.employer.id:
        doc["employer"]["id"] = oid(body.employer.id)
    try:
        doc["_id"] = (await db.employees.insert_one(doc)).inserted_id
    except DuplicateKeyError:
        raise HTTPException(409, "Darbuotojas su tokiu el. paštu jau yra")
    return clean(doc)


@router.get("/employees/expiring-certifications", tags=["Darbuotojai"],
            summary="Sertifikatai, kurių galiojimas baigiasi per N dienų (cache)")
async def expiring_certifications(days: int = 30, _=Depends(current_user)):
    async def produce():
        t = now()
        pipeline = [
            {"$match": {"status": "active"}},
            {"$unwind": "$certifications"},
            {"$match": {"certifications.expires_at": {"$lte": t + timedelta(days=days)}}},
            {"$project": {"first_name": 1, "last_name": 1, "department": 1, "position": 1,
                          "certification": "$certifications",
                          "expired": {"$lt": ["$certifications.expires_at", t]}}},
            {"$sort": {"certification.expires_at": 1}},
        ]
        return clean(await (await db.employees.aggregate(pipeline)).to_list())
    data, hit = await cached(make_key("certs:expiring", days=days), config.REPORT_CACHE_TTL, produce)
    return {"cached": hit, "items": data}


@router.get("/employees/{employee_id}", tags=["Darbuotojai"], summary="Darbuotojo kortelė su reisais ir pamainomis")
async def get_employee(employee_id: str, _=Depends(current_user)):
    emp = await get_or_404(db.employees, employee_id, "Darbuotojas")
    t = now()
    emp["upcoming_flights"] = await db.flights.find(
        {"crew.employee_id": emp["_id"], "scheduled_time": {"$gte": t - timedelta(hours=6)}},
        {"flight_number": 1, "scheduled_time": 1, "direction": 1, "other_city": 1, "status": 1, "crew.$": 1},
    ).sort("scheduled_time").limit(20).to_list()
    emp["shifts"] = await db.shifts.find({"employee_id": emp["_id"]}).sort("start", -1).limit(14).to_list()
    return clean(emp)


@router.put("/employees/{employee_id}", tags=["Darbuotojai"], summary="Atnaujinti darbuotojo duomenis")
async def update_employee(employee_id: str, body: EmployeeIn, _=Depends(hr)):
    await get_or_404(db.employees, employee_id, "Darbuotojas")
    upd = body.model_dump() | {"birth_date": _dt(body.birth_date), "email": body.email.lower()}
    upd["hired_at"] = _dt(body.hired_at) if body.hired_at else None
    if upd["hired_at"] is None:
        upd.pop("hired_at")
    if body.employer.id:
        upd["employer"]["id"] = oid(body.employer.id)
    emp = await db.employees.find_one_and_update({"_id": oid(employee_id)}, {"$set": upd},
                                                 return_document=ReturnDocument.AFTER)
    return clean(emp)


@router.delete("/employees/{employee_id}", tags=["Darbuotojai"], summary="Atleisti darbuotoją (žymima būsena)")
async def terminate_employee(employee_id: str, _=Depends(hr)):
    emp = await get_or_404(db.employees, employee_id, "Darbuotojas")
    await db.employees.update_one({"_id": emp["_id"]}, {"$set": {"status": "terminated", "terminated_at": now()}})
    await db.shifts.delete_many({"employee_id": emp["_id"], "status": "planned"})
    return {"ok": True}


@router.post("/employees/{employee_id}/certifications", tags=["Darbuotojai"], status_code=201,
             summary="Pridėti / atnaujinti sertifikatą")
async def add_certification(employee_id: str, body: CertificationIn, _=Depends(hr)):
    if body.type not in CERT_TYPES:
        raise HTTPException(400, f"Sertifikato tipas: {', '.join(CERT_TYPES)}")
    if body.expires_at <= body.issued_at:
        raise HTTPException(400, "Galiojimo pabaiga turi būti po išdavimo datos")
    emp = await get_or_404(db.employees, employee_id, "Darbuotojas")
    cert = {"type": body.type, "number": body.number,
            "issued_at": _dt(body.issued_at), "expires_at": _dt(body.expires_at)}
    await db.employees.update_one({"_id": emp["_id"]}, {"$pull": {"certifications": {"type": body.type}}})
    emp = await db.employees.find_one_and_update({"_id": emp["_id"]}, {"$push": {"certifications": cert}},
                                                 return_document=ReturnDocument.AFTER)
    await invalidate("certs:*")
    return clean(emp)


@router.delete("/employees/{employee_id}/certifications/{cert_type}", tags=["Darbuotojai"],
               summary="Pašalinti sertifikatą")
async def remove_certification(employee_id: str, cert_type: str, _=Depends(hr)):
    emp = await db.employees.find_one_and_update({"_id": oid(employee_id)},
                                                 {"$pull": {"certifications": {"type": cert_type}}},
                                                 return_document=ReturnDocument.AFTER)
    if not emp:
        raise HTTPException(404, "Darbuotojas nerastas")
    await invalidate("certs:*")
    return clean(emp)


# ---------------- Pamainos ----------------
@router.get("/shifts", tags=["Pamainos"], summary="Pamainų sąrašas")
async def list_shifts(day: date | None = None, employee_id: str | None = None, department: str | None = None,
                      _=Depends(current_user)):
    q: dict = {}
    if employee_id:
        q["employee_id"] = oid(employee_id)
    else:
        start, end = day_range(day or now().date())
        q["start"] = {"$gte": start - timedelta(hours=12), "$lt": end}
        q["end"] = {"$gt": start}
    if department:
        q["department"] = department
    return clean(await db.shifts.find(q).sort("start").limit(1000).to_list())


@router.get("/shifts/current", tags=["Pamainos"], summary="Šiuo metu dirbantys darbuotojai")
async def current_shifts(_=Depends(current_user)):
    t = now()
    rows = await db.shifts.find({"status": "in_progress"}).sort("department").to_list()
    late = await db.shifts.find({"status": "planned", "start": {"$lte": t}, "end": {"$gt": t}}).to_list()
    return clean({"on_duty": rows, "not_checked_in": late})


@router.post("/shifts", tags=["Pamainos"], status_code=201, summary="Suplanuoti pamainą (tikrinamas persidengimas)")
async def create_shift(body: ShiftIn, _=Depends(hr)):
    emp = await get_or_404(db.employees, body.employee_id, "Darbuotojas")
    start, end = naive_utc(body.start), naive_utc(body.end)
    if not timedelta(hours=1) <= end - start <= timedelta(hours=13):
        raise HTTPException(400, "Pamainos trukmė turi būti nuo 1 iki 13 valandų")
    clash = await db.shifts.find_one({"employee_id": emp["_id"], "start": {"$lt": end}, "end": {"$gt": start}})
    if clash:
        raise HTTPException(409, "Darbuotojas tuo metu jau turi pamainą")
    prev = await db.shifts.find_one({"employee_id": emp["_id"], "end": {"$lte": start,
                                                                        "$gt": start - timedelta(hours=11)}})
    if prev:
        raise HTTPException(409, "Tarp pamainų turi būti bent 11 val. poilsio")
    doc = {"employee_id": emp["_id"], "employee_name": f"{emp['first_name']} {emp['last_name']}",
           "department": emp["department"], "position": emp["position"], "start": start, "end": end,
           "location": body.location, "status": "planned", "check_in": None, "check_out": None,
           "created_at": now()}
    doc["_id"] = (await db.shifts.insert_one(doc)).inserted_id
    return clean(doc)


@router.post("/shifts/{shift_id}/check-in", tags=["Pamainos"], summary="Darbuotojas atsižymi atvykęs")
async def check_in(shift_id: str, _=Depends(current_user)):
    s = await get_or_404(db.shifts, shift_id, "Pamaina")
    if s["status"] != "planned":
        raise HTTPException(409, "Pamaina jau pradėta arba baigta")
    t = now()
    s = await db.shifts.find_one_and_update({"_id": s["_id"]}, {"$set": {"status": "in_progress", "check_in": t}},
                                            return_document=ReturnDocument.AFTER)
    await emit("staff_events", {"ts": t, "employee_id": str(s["employee_id"]), "employee_name": s["employee_name"],
                                "department": s["department"], "position": s["position"], "event": "check_in",
                                "shift_id": str(s["_id"])})
    await invalidate("dashboard*")
    return clean(s)


@router.post("/shifts/{shift_id}/check-out", tags=["Pamainos"], summary="Darbuotojas atsižymi išeinantis")
async def check_out(shift_id: str, _=Depends(current_user)):
    s = await get_or_404(db.shifts, shift_id, "Pamaina")
    if s["status"] != "in_progress":
        raise HTTPException(409, "Pamaina nepradėta")
    t = now()
    hours = round((t - s["check_in"]).total_seconds() / 3600, 2)
    s = await db.shifts.find_one_and_update({"_id": s["_id"]},
                                            {"$set": {"status": "completed", "check_out": t, "hours": hours}},
                                            return_document=ReturnDocument.AFTER)
    await emit("staff_events", {"ts": t, "employee_id": str(s["employee_id"]), "employee_name": s["employee_name"],
                                "department": s["department"], "position": s["position"], "event": "check_out",
                                "shift_id": str(s["_id"]), "hours": hours})
    await invalidate("dashboard*")
    return clean(s)
