"""Aviakompanijos, orlaiviai ir jų techninė priežiūra, oro uostai, terminalai, vartai."""
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from ..auth import current_user, require
from ..db import db
from ..utils import clean, day_range, get_or_404, naive_utc, now, oid

router = APIRouter(prefix="/api")
dispatcher = require("dispatcher")


# ---------------- Aviakompanijos ----------------
class AirlineIn(BaseModel):
    code: str = Field(min_length=2, max_length=3, description="IATA kodas")
    name: str
    country: str
    contact_email: str | None = None


@router.get("/airlines", tags=["Aviakompanijos"], summary="Aviakompanijų sąrašas")
async def list_airlines(_=Depends(current_user)):
    pipeline = [
        {"$lookup": {"from": "aircraft", "localField": "_id", "foreignField": "airline_id", "as": "fleet"}},
        {"$addFields": {"fleet_size": {"$size": "$fleet"}}},
        {"$project": {"fleet": 0}},
        {"$sort": {"code": 1}},
    ]
    return clean(await (await db.airlines.aggregate(pipeline)).to_list())


@router.post("/airlines", tags=["Aviakompanijos"], status_code=201, summary="Sukurti aviakompaniją")
async def create_airline(body: AirlineIn, _=Depends(dispatcher)):
    doc = body.model_dump() | {"code": body.code.upper(), "created_at": now()}
    try:
        doc["_id"] = (await db.airlines.insert_one(doc)).inserted_id
    except DuplicateKeyError:
        raise HTTPException(409, "Aviakompanija su tokiu kodu jau yra")
    return clean(doc)


@router.get("/airlines/{airline_id}", tags=["Aviakompanijos"], summary="Aviakompanija su laivynu")
async def get_airline(airline_id: str, _=Depends(current_user)):
    airline = await get_or_404(db.airlines, airline_id, "Aviakompanija")
    airline["fleet"] = await db.aircraft.find({"airline_id": airline["_id"]}).to_list()
    return clean(airline)


@router.put("/airlines/{airline_id}", tags=["Aviakompanijos"], summary="Atnaujinti aviakompaniją")
async def update_airline(airline_id: str, body: AirlineIn, _=Depends(dispatcher)):
    await get_or_404(db.airlines, airline_id, "Aviakompanija")
    await db.airlines.update_one({"_id": oid(airline_id)}, {"$set": body.model_dump() | {"code": body.code.upper()}})
    return clean(await db.airlines.find_one({"_id": oid(airline_id)}))


@router.delete("/airlines/{airline_id}", tags=["Aviakompanijos"], summary="Ištrinti aviakompaniją")
async def delete_airline(airline_id: str, _=Depends(dispatcher)):
    _id = oid(airline_id)
    if await db.flights.count_documents({"airline_id": _id}, limit=1):
        raise HTTPException(409, "Aviakompanija turi reisų - ištrinti negalima")
    await db.aircraft.delete_many({"airline_id": _id})
    await db.airlines.delete_one({"_id": _id})
    return {"ok": True}


# ---------------- Orlaiviai ----------------
class AircraftIn(BaseModel):
    registration: str
    airline_id: str
    model: str
    capacity: int = Field(gt=0)
    manufactured_year: int | None = None
    status: str = Field("active", pattern="^(active|maintenance|retired)$")


class MaintenanceIn(BaseModel):
    type: str = Field(description="A-check, C-check, variklio patikra...")
    start: datetime
    end: datetime
    notes: str = ""


@router.get("/aircraft", tags=["Orlaiviai"], summary="Orlaivių sąrašas")
async def list_aircraft(airline_id: str | None = None, status: str | None = None, _=Depends(current_user)):
    q = {}
    if airline_id:
        q["airline_id"] = oid(airline_id)
    if status:
        q["status"] = status
    return clean(await db.aircraft.find(q).sort("registration").to_list())


@router.post("/aircraft", tags=["Orlaiviai"], status_code=201, summary="Registruoti orlaivį")
async def create_aircraft(body: AircraftIn, _=Depends(dispatcher)):
    airline = await get_or_404(db.airlines, body.airline_id, "Aviakompanija")
    doc = body.model_dump() | {"airline_id": airline["_id"], "airline_code": airline["code"],
                               "registration": body.registration.upper(), "created_at": now()}
    try:
        doc["_id"] = (await db.aircraft.insert_one(doc)).inserted_id
    except DuplicateKeyError:
        raise HTTPException(409, "Orlaivis su tokia registracija jau yra")
    return clean(doc)


@router.get("/aircraft/{aircraft_id}", tags=["Orlaiviai"], summary="Orlaivis su priežiūros istorija ir reisais")
async def get_aircraft(aircraft_id: str, _=Depends(current_user)):
    ac = await get_or_404(db.aircraft, aircraft_id, "Orlaivis")
    ac["maintenance"] = await db.maintenance.find({"aircraft_id": ac["_id"]}).sort("start", -1).to_list()
    ac["upcoming_flights"] = await db.flights.find(
        {"aircraft_id": ac["_id"], "scheduled_time": {"$gte": now()}},
        {"flight_number": 1, "scheduled_time": 1, "direction": 1, "other_airport": 1, "status": 1},
    ).sort("scheduled_time").limit(20).to_list()
    return clean(ac)


@router.patch("/aircraft/{aircraft_id}/status", tags=["Orlaiviai"], summary="Keisti orlaivio būseną")
async def set_aircraft_status(aircraft_id: str, status: str = Query(pattern="^(active|maintenance|retired)$"),
                              _=Depends(dispatcher)):
    await get_or_404(db.aircraft, aircraft_id, "Orlaivis")
    await db.aircraft.update_one({"_id": oid(aircraft_id)}, {"$set": {"status": status}})
    return clean(await db.aircraft.find_one({"_id": oid(aircraft_id)}))


@router.post("/aircraft/{aircraft_id}/maintenance", tags=["Orlaiviai"], status_code=201,
             summary="Suplanuoti techninę priežiūrą")
async def add_maintenance(aircraft_id: str, body: MaintenanceIn, _=Depends(dispatcher)):
    ac = await get_or_404(db.aircraft, aircraft_id, "Orlaivis")
    start, end = naive_utc(body.start), naive_utc(body.end)
    if end <= start:
        raise HTTPException(400, "Pabaiga turi būti vėliau nei pradžia")
    clash = await db.flights.find_one({"aircraft_id": ac["_id"], "status": {"$ne": "cancelled"},
                                       "scheduled_time": {"$gte": start, "$lte": end}})
    if clash:
        raise HTTPException(409, f"Orlaivis tuo metu priskirtas reisui {clash['flight_number']}")
    doc = {"aircraft_id": ac["_id"], "registration": ac["registration"], "type": body.type,
           "start": start, "end": end, "notes": body.notes, "created_at": now()}
    doc["_id"] = (await db.maintenance.insert_one(doc)).inserted_id
    return clean(doc)


# ---------------- Oro uostai (kryptys) ----------------
class AirportIn(BaseModel):
    iata: str = Field(min_length=3, max_length=3)
    name: str
    city: str
    country: str


@router.get("/airports", tags=["Kryptys"], summary="Oro uostų (krypčių) sąrašas")
async def list_airports(_=Depends(current_user)):
    return clean(await db.airports.find().sort("iata").to_list())


@router.post("/airports", tags=["Kryptys"], status_code=201, summary="Pridėti oro uostą")
async def create_airport(body: AirportIn, _=Depends(dispatcher)):
    doc = body.model_dump() | {"iata": body.iata.upper()}
    try:
        doc["_id"] = (await db.airports.insert_one(doc)).inserted_id
    except DuplicateKeyError:
        raise HTTPException(409, "Toks oro uostas jau yra")
    return clean(doc)


# ---------------- Terminalai ir vartai ----------------
class TerminalIn(BaseModel):
    code: str
    name: str


class GateIn(BaseModel):
    code: str
    terminal_code: str
    type: str = Field("contact", pattern="^(contact|remote)$", description="contact - su teleskopiniu trapu, remote - autobusu")
    status: str = Field("open", pattern="^(open|closed|maintenance)$")


@router.get("/terminals", tags=["Terminalai ir vartai"], summary="Terminalai su vartais")
async def list_terminals(_=Depends(current_user)):
    terminals = await db.terminals.find().sort("code").to_list()
    for t in terminals:
        t["gates"] = await db.gates.find({"terminal_code": t["code"]}).sort("code").to_list()
    return clean(terminals)


@router.post("/terminals", tags=["Terminalai ir vartai"], status_code=201, summary="Sukurti terminalą")
async def create_terminal(body: TerminalIn, _=Depends(dispatcher)):
    doc = body.model_dump()
    try:
        doc["_id"] = (await db.terminals.insert_one(doc)).inserted_id
    except DuplicateKeyError:
        raise HTTPException(409, "Toks terminalas jau yra")
    return clean(doc)


@router.get("/gates", tags=["Terminalai ir vartai"], summary="Vartų sąrašas")
async def list_gates(terminal: str | None = None, status: str | None = None, _=Depends(current_user)):
    q = {}
    if terminal:
        q["terminal_code"] = terminal
    if status:
        q["status"] = status
    return clean(await db.gates.find(q).sort("code").to_list())


@router.post("/gates", tags=["Terminalai ir vartai"], status_code=201, summary="Sukurti vartus")
async def create_gate(body: GateIn, _=Depends(dispatcher)):
    if not await db.terminals.find_one({"code": body.terminal_code}):
        raise HTTPException(404, "Terminalas nerastas")
    doc = body.model_dump()
    try:
        doc["_id"] = (await db.gates.insert_one(doc)).inserted_id
    except DuplicateKeyError:
        raise HTTPException(409, "Tokie vartai jau yra")
    return clean(doc)


@router.patch("/gates/{gate_id}/status", tags=["Terminalai ir vartai"], summary="Atidaryti / uždaryti vartus")
async def set_gate_status(gate_id: str, status: str = Query(pattern="^(open|closed|maintenance)$"),
                          _=Depends(dispatcher)):
    await get_or_404(db.gates, gate_id, "Vartai")
    await db.gates.update_one({"_id": oid(gate_id)}, {"$set": {"status": status}})
    return clean(await db.gates.find_one({"_id": oid(gate_id)}))


@router.get("/gates/{gate_id}/schedule", tags=["Terminalai ir vartai"], summary="Vartų užimtumas per dieną")
async def gate_schedule(gate_id: str, day: date | None = None, _=Depends(current_user)):
    gate = await get_or_404(db.gates, gate_id, "Vartai")
    start, end = day_range(day or now().date())
    flights = await db.flights.find(
        {"gate_id": gate["_id"], "scheduled_time": {"$gte": start - timedelta(hours=2), "$lt": end}},
        {"crew": 0, "status_history": 0},
    ).sort("scheduled_time").to_list()
    return clean({"gate": gate, "flights": flights})
