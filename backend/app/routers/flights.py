"""Reisų tvarkaraščiai, konkretūs reisai, vartų / orlaivių / įgulos priskyrimas, švieslentė."""
import random
import re
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from .. import config
from ..auth import current_user, require
from ..cache import cached, invalidate, make_key, redis_lock
from ..db import db
from ..events import emit, flight_event_row
from ..utils import clean, day_range, get_or_404, naive_utc, now, oid

router = APIRouter(prefix="/api")
dispatcher = require("dispatcher")

STATUSES = {
    "departure": ["scheduled", "delayed", "boarding", "gate_closed", "departed", "cancelled"],
    "arrival": ["scheduled", "delayed", "approaching", "landed", "cancelled"],
}
FINAL = {"departed", "landed", "cancelled"}

# Įgulos rolė -> bent vienas iš reikalingų galiojančių sertifikatų
ROLE_CERTS = {
    "captain": ["ATPL"],
    "first_officer": ["ATPL", "CPL"],
    "cabin_crew": ["CABIN_CREW"],
    "ground_handler": ["RAMP_SAFETY"],
    "gate_agent": ["PASSENGER_SERVICE"],
}


def occupancy(f: dict) -> tuple[datetime, datetime]:
    """Laiko langas, kai reisas užima vartus."""
    t = f.get("estimated_time") or f["scheduled_time"]
    if f["direction"] == "departure":
        return t - timedelta(minutes=60), t + timedelta(minutes=15)
    return t - timedelta(minutes=10), t + timedelta(minutes=45)


def overlaps(a: tuple, b: tuple) -> bool:
    return a[0] < b[1] and b[0] < a[1]


async def on_flight_changed():
    await invalidate("board:*", "dashboard*")


async def find_flight(flight_id: str) -> dict:
    return await get_or_404(db.flights, flight_id, "Reisas")


# ---------------- Tvarkaraščiai ----------------
class ScheduleIn(BaseModel):
    flight_number: str
    airline_id: str
    direction: str = Field(pattern="^(departure|arrival)$")
    other_airport: str = Field(description="Atvykimo / išvykimo oro uosto IATA kodas")
    time: str = Field(pattern=r"^\d{2}:\d{2}$", description="Laikas HH:MM (UTC)")
    days_of_week: list[int] = Field(description="1 = pirmadienis ... 7 = sekmadienis")
    valid_from: date
    valid_to: date
    default_aircraft_model: str | None = None


class GenerateIn(BaseModel):
    date_from: date
    date_to: date


@router.get("/schedules", tags=["Tvarkaraščiai"], summary="Reisų tvarkaraščiai")
async def list_schedules(airline_id: str | None = None, _=Depends(current_user)):
    q = {"airline_id": oid(airline_id)} if airline_id else {}
    return clean(await db.schedules.find(q).sort([("direction", 1), ("time", 1)]).to_list())


@router.post("/schedules", tags=["Tvarkaraščiai"], status_code=201, summary="Sukurti pasikartojantį tvarkaraštį")
async def create_schedule(body: ScheduleIn, _=Depends(dispatcher)):
    airline = await get_or_404(db.airlines, body.airline_id, "Aviakompanija")
    airport = await db.airports.find_one({"iata": body.other_airport.upper()})
    if not airport:
        raise HTTPException(404, "Oro uostas nerastas")
    if not body.days_of_week or any(d < 1 or d > 7 for d in body.days_of_week):
        raise HTTPException(400, "Savaitės dienos turi būti 1..7")
    doc = body.model_dump() | {
        "airline_id": airline["_id"], "airline_code": airline["code"],
        "other_airport": airport["iata"], "other_city": airport["city"],
        "valid_from": datetime.combine(body.valid_from, time.min),
        "valid_to": datetime.combine(body.valid_to, time.min),
        "flight_number": body.flight_number.upper(), "created_at": now(),
    }
    doc["_id"] = (await db.schedules.insert_one(doc)).inserted_id
    return clean(doc)


@router.delete("/schedules/{schedule_id}", tags=["Tvarkaraščiai"], summary="Ištrinti tvarkaraštį")
async def delete_schedule(schedule_id: str, _=Depends(dispatcher)):
    await db.schedules.delete_one({"_id": oid(schedule_id)})
    return {"ok": True}


def build_flight(schedule: dict, d: date, aircraft: dict | None = None) -> dict:
    hh, mm = map(int, schedule["time"].split(":"))
    sched = datetime.combine(d, time(hh, mm))
    capacity = aircraft["capacity"] if aircraft else 150
    return {
        "flight_number": schedule["flight_number"],
        "schedule_id": schedule["_id"],
        "airline_id": schedule["airline_id"],
        "airline_code": schedule["airline_code"],
        "direction": schedule["direction"],
        "other_airport": schedule["other_airport"],
        "other_city": schedule["other_city"],
        "scheduled_time": sched,
        "estimated_time": None,
        "actual_time": None,
        "status": "scheduled",
        "gate_id": None, "gate_code": None, "terminal_code": None,
        "aircraft_id": aircraft["_id"] if aircraft else None,
        "aircraft_registration": aircraft["registration"] if aircraft else None,
        "aircraft_model": aircraft["model"] if aircraft else schedule.get("default_aircraft_model"),
        "passengers_expected": int(capacity * random.uniform(0.55, 0.95)),
        "crew": [],
        "status_history": [{"status": "scheduled", "at": now(), "by": "system"}],
        "created_at": now(),
    }


@router.post("/schedules/{schedule_id}/generate", tags=["Tvarkaraščiai"],
             summary="Sugeneruoti konkrečius reisus pagal tvarkaraštį")
async def generate_flights(schedule_id: str, body: GenerateIn, _=Depends(dispatcher)):
    schedule = await get_or_404(db.schedules, schedule_id, "Tvarkaraštis")
    if (body.date_to - body.date_from).days > 92:
        raise HTTPException(400, "Daugiausiai 92 dienos vienu kartu")
    created = 0
    d = max(body.date_from, schedule["valid_from"].date())
    last = min(body.date_to, schedule["valid_to"].date())
    while d <= last:
        if d.isoweekday() in schedule["days_of_week"]:
            try:
                await db.flights.insert_one(build_flight(schedule, d))
                created += 1
            except DuplicateKeyError:
                pass
        d += timedelta(days=1)
    await on_flight_changed()
    return {"created": created}


# ---------------- Reisai ----------------
class FlightIn(BaseModel):
    flight_number: str
    airline_id: str
    direction: str = Field(pattern="^(departure|arrival)$")
    other_airport: str
    scheduled_time: datetime
    passengers_expected: int = 0


class StatusIn(BaseModel):
    status: str
    estimated_time: datetime | None = None
    actual_time: datetime | None = None
    note: str = ""


class GateAssignIn(BaseModel):
    gate_id: str


class AircraftAssignIn(BaseModel):
    aircraft_id: str


class CrewIn(BaseModel):
    employee_id: str
    role: str = Field(description="captain | first_officer | cabin_crew | ground_handler | gate_agent")


class ScanIn(BaseModel):
    checkpoint: str = Field(pattern="^(security|boarding)$")
    count: int = Field(1, ge=1, le=500)


@router.get("/flights", tags=["Reisai"], summary="Reisų sąrašas (filtruojamas)")
async def list_flights(day: date | None = None, direction: str | None = None, airline: str | None = None,
                       status: str | None = None, terminal: str | None = None, q: str | None = None,
                       _=Depends(current_user)):
    start, end = day_range(day or now().date())
    query: dict = {"scheduled_time": {"$gte": start, "$lt": end}}
    if direction:
        query["direction"] = direction
    if airline:
        query["airline_code"] = airline.upper()
    if status:
        query["status"] = status
    if terminal:
        query["terminal_code"] = terminal
    if q:
        rx = {"$regex": re.escape(q), "$options": "i"}
        query["$or"] = [{"flight_number": rx}, {"other_city": rx}, {"other_airport": rx}]
    flights = await db.flights.find(query, {"status_history": 0}).sort("scheduled_time").to_list(1000)
    return clean(flights)


@router.post("/flights", tags=["Reisai"], status_code=201, summary="Sukurti pavienį (ne tvarkaraštinį) reisą")
async def create_flight(body: FlightIn, _=Depends(dispatcher)):
    airline = await get_or_404(db.airlines, body.airline_id, "Aviakompanija")
    airport = await db.airports.find_one({"iata": body.other_airport.upper()})
    if not airport:
        raise HTTPException(404, "Oro uostas nerastas")
    schedule_like = {"_id": None, "flight_number": body.flight_number.upper(), "airline_id": airline["_id"],
                     "airline_code": airline["code"], "direction": body.direction,
                     "other_airport": airport["iata"], "other_city": airport["city"],
                     "time": "00:00"}
    doc = build_flight(schedule_like, date.today())
    doc["scheduled_time"] = naive_utc(body.scheduled_time)
    doc["passengers_expected"] = body.passengers_expected
    try:
        doc["_id"] = (await db.flights.insert_one(doc)).inserted_id
    except DuplicateKeyError:
        raise HTTPException(409, "Toks reisas tuo laiku jau yra")
    await emit("flight_events", flight_event_row(doc, "created", now()))
    await on_flight_changed()
    return clean(doc)


@router.get("/flights/{flight_id}", tags=["Reisai"], summary="Reiso informacija su aviakompanija, orlaiviu, vartais")
async def get_flight(flight_id: str, _=Depends(current_user)):
    f = await find_flight(flight_id)
    f["airline"] = await db.airlines.find_one({"_id": f["airline_id"]})
    f["aircraft"] = await db.aircraft.find_one({"_id": f["aircraft_id"]}) if f.get("aircraft_id") else None
    f["gate"] = await db.gates.find_one({"_id": f["gate_id"]}) if f.get("gate_id") else None
    return clean(f)


@router.patch("/flights/{flight_id}/status", tags=["Reisai"], summary="Keisti reiso būseną")
async def change_status(flight_id: str, body: StatusIn, user=Depends(dispatcher)):
    f = await find_flight(flight_id)
    if body.status not in STATUSES[f["direction"]]:
        raise HTTPException(400, f"Galimos būsenos: {', '.join(STATUSES[f['direction']])}")
    if f["status"] in FINAL:
        raise HTTPException(409, f"Reisas jau baigtas (būsena: {f['status']})")
    upd: dict = {"status": body.status}
    if body.status == "delayed":
        if not body.estimated_time:
            raise HTTPException(400, "Vėluojančiam reisui būtina nurodyti numatomą laiką (estimated_time)")
        upd["estimated_time"] = naive_utc(body.estimated_time)
    elif body.estimated_time:
        upd["estimated_time"] = naive_utc(body.estimated_time)
    delay = None
    if body.status in ("departed", "landed"):
        actual = naive_utc(body.actual_time) or now()
        upd["actual_time"] = actual
        delay = max(0, int((actual - f["scheduled_time"]).total_seconds() // 60))
        upd["delay_min"] = delay
    f = await db.flights.find_one_and_update(
        {"_id": f["_id"]},
        {"$set": upd, "$push": {"status_history": {"status": body.status, "at": now(),
                                                   "by": user["username"], "note": body.note}}},
        return_document=ReturnDocument.AFTER,
    )
    event = "completed" if body.status in ("departed", "landed") else \
        "cancelled" if body.status == "cancelled" else "status_change"
    await emit("flight_events", flight_event_row(f, event, now(), delay_min=delay or 0))
    await on_flight_changed()
    return clean(f)


@router.put("/flights/{flight_id}/gate", tags=["Reisai"],
            summary="Priskirti vartus (Redis užraktas + konfliktų tikrinimas)")
async def assign_gate(flight_id: str, body: GateAssignIn, _=Depends(dispatcher)):
    f = await find_flight(flight_id)
    if f["status"] in FINAL:
        raise HTTPException(409, "Baigtam reisui vartų keisti negalima")
    gate = await get_or_404(db.gates, body.gate_id, "Vartai")
    if gate["status"] != "open":
        raise HTTPException(409, f"Vartai {gate['code']} neveikia (būsena: {gate['status']})")

    # Užraktas neleidžia dviem dispečeriams tuo pačiu metu priskirti tų pačių vartų
    async with redis_lock(f"gate:{gate['_id']}"):
        window = occupancy(f)
        candidates = db.flights.find({
            "gate_id": gate["_id"], "_id": {"$ne": f["_id"]}, "status": {"$ne": "cancelled"},
            "scheduled_time": {"$gte": window[0] - timedelta(hours=4), "$lte": window[1] + timedelta(hours=4)},
        })
        async for other in candidates:
            if overlaps(window, occupancy(other)):
                t = (other.get("estimated_time") or other["scheduled_time"]).strftime("%H:%M")
                raise HTTPException(409, f"Vartai {gate['code']} tuo metu užimti reiso {other['flight_number']} ({t} UTC)")
        f = await db.flights.find_one_and_update(
            {"_id": f["_id"]},
            {"$set": {"gate_id": gate["_id"], "gate_code": gate["code"], "terminal_code": gate["terminal_code"]}},
            return_document=ReturnDocument.AFTER,
        )
    await emit("flight_events", flight_event_row(f, "gate_assigned", now()))
    await on_flight_changed()
    return clean(f)


@router.put("/flights/{flight_id}/aircraft", tags=["Reisai"], summary="Priskirti orlaivį")
async def assign_aircraft(flight_id: str, body: AircraftAssignIn, _=Depends(dispatcher)):
    f = await find_flight(flight_id)
    ac = await get_or_404(db.aircraft, body.aircraft_id, "Orlaivis")
    if ac["airline_id"] != f["airline_id"]:
        raise HTTPException(409, "Orlaivis priklauso kitai aviakompanijai")
    if ac["status"] != "active":
        raise HTTPException(409, f"Orlaivis neaktyvus (būsena: {ac['status']})")
    t = f["scheduled_time"]
    if await db.maintenance.find_one({"aircraft_id": ac["_id"], "start": {"$lte": t}, "end": {"$gte": t}}):
        raise HTTPException(409, "Orlaivis tuo metu suplanuotas techninei priežiūrai")
    async with redis_lock(f"aircraft:{ac['_id']}"):
        clash = await db.flights.find_one({
            "aircraft_id": ac["_id"], "_id": {"$ne": f["_id"]}, "status": {"$ne": "cancelled"},
            "scheduled_time": {"$gt": t - timedelta(minutes=90), "$lt": t + timedelta(minutes=90)},
        })
        if clash:
            raise HTTPException(409, f"Orlaivis jau naudojamas reisui {clash['flight_number']}")
        f = await db.flights.find_one_and_update(
            {"_id": f["_id"]},
            {"$set": {"aircraft_id": ac["_id"], "aircraft_registration": ac["registration"],
                      "aircraft_model": ac["model"]}},
            return_document=ReturnDocument.AFTER,
        )
    await on_flight_changed()
    return clean(f)


@router.post("/flights/{flight_id}/crew", tags=["Reisai"],
             summary="Priskirti darbuotoją įgulai (tikrinami sertifikatai ir užimtumas)")
async def add_crew(flight_id: str, body: CrewIn, _=Depends(dispatcher)):
    f = await find_flight(flight_id)
    if body.role not in ROLE_CERTS:
        raise HTTPException(400, f"Rolė turi būti: {', '.join(ROLE_CERTS)}")
    emp = await get_or_404(db.employees, body.employee_id, "Darbuotojas")
    if emp.get("status") != "active":
        raise HTTPException(409, "Darbuotojas neaktyvus")
    t = f["scheduled_time"]
    valid = [c["type"] for c in emp.get("certifications", []) if c["expires_at"] >= t]
    if not set(valid) & set(ROLE_CERTS[body.role]):
        raise HTTPException(409, f"Darbuotojas neturi galiojančio sertifikato ({' arba '.join(ROLE_CERTS[body.role])}) "
                                 f"rolei '{body.role}' reiso dieną")
    async with redis_lock(f"employee:{emp['_id']}"):
        if any(c["employee_id"] == emp["_id"] for c in f.get("crew", [])):
            raise HTTPException(409, "Darbuotojas jau priskirtas šiam reisui")
        clash = await db.flights.find_one({
            "crew.employee_id": emp["_id"], "_id": {"$ne": f["_id"]}, "status": {"$ne": "cancelled"},
            "scheduled_time": {"$gt": t - timedelta(hours=3), "$lt": t + timedelta(hours=3)},
        })
        if clash:
            raise HTTPException(409, f"Darbuotojas tuo metu dirba reise {clash['flight_number']}")
        member = {"employee_id": emp["_id"], "name": f"{emp['first_name']} {emp['last_name']}", "role": body.role}
        f = await db.flights.find_one_and_update({"_id": f["_id"]}, {"$push": {"crew": member}},
                                                 return_document=ReturnDocument.AFTER)
    return clean(f)


@router.delete("/flights/{flight_id}/crew/{employee_id}", tags=["Reisai"], summary="Pašalinti iš įgulos")
async def remove_crew(flight_id: str, employee_id: str, _=Depends(dispatcher)):
    f = await db.flights.find_one_and_update({"_id": oid(flight_id)},
                                             {"$pull": {"crew": {"employee_id": oid(employee_id)}}},
                                             return_document=ReturnDocument.AFTER)
    if not f:
        raise HTTPException(404, "Reisas nerastas")
    return clean(f)


@router.post("/flights/{flight_id}/scans", tags=["Reisai"],
             summary="Užregistruoti keleivių įlaipinimo kortelių skenavimus (saugumo patikra / įlaipinimas)")
async def passenger_scans(flight_id: str, body: ScanIn, _=Depends(current_user)):
    f = await find_flight(flight_id)
    rows = [{"ts": now(), "flight_id": str(f["_id"]), "flight_number": f["flight_number"],
             "airline_code": f["airline_code"], "checkpoint": body.checkpoint,
             "terminal": f.get("terminal_code") or "", "gate": f.get("gate_code") or "",
             "wait_sec": random.randint(30, 900) if body.checkpoint == "security" else random.randint(5, 60)}
            for _ in range(body.count)]
    await emit("passenger_events", *rows)
    return {"recorded": body.count}


# ---------------- Švieslentė (FIDS) ----------------
@router.get("/board", tags=["Švieslentė"],
            summary="Išvykimų / atvykimų švieslentė (vieša, saugoma Redis cache)")
async def board(response: Response, direction: str = "departure", terminal: str | None = None):
    if direction not in STATUSES:
        raise HTTPException(400, "direction: departure | arrival")
    key = make_key(f"board:{direction}", terminal=terminal)

    async def produce():
        t = now()
        lo, hi = t - timedelta(hours=2), t + timedelta(hours=12)
        q: dict = {"direction": direction, "$and": [
            # vėluojančius reisus rodome pagal naują (numatomą) laiką, kitus - pagal planuotą
            {"$or": [{"estimated_time": {"$gte": lo, "$lte": hi}},
                     {"estimated_time": None, "scheduled_time": {"$gte": lo, "$lte": hi}}]},
            # baigti reisai rodomi dar 30 min.
            {"$or": [{"actual_time": None}, {"actual_time": {"$gte": t - timedelta(minutes=30)}}]},
        ]}
        if terminal:
            q["terminal_code"] = terminal
        rows = await db.flights.find(q, {
            "flight_number": 1, "airline_code": 1, "other_airport": 1, "other_city": 1, "scheduled_time": 1,
            "estimated_time": 1, "actual_time": 1, "status": 1, "gate_code": 1, "terminal_code": 1,
        }).sort("scheduled_time").limit(60).to_list()
        return {"generated_at": t, "direction": direction, "flights": clean(rows)}

    data, hit = await cached(key, config.BOARD_CACHE_TTL, produce)
    response.headers["X-Cache"] = "HIT" if hit else "MISS"
    return data | {"cached": hit}
