import asyncio
import logging
import re
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pymongo import ASCENDING, DESCENDING, TEXT
from starlette.concurrency import run_in_threadpool

from .auth import current_user
from .db import db, redis
from .events import create_tables, query
from .routers import auth, flights, infrastructure, reports, shops, staff
from .utils import clean

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("airport")


async def create_indexes():
    await db.users.create_index("username", unique=True)
    await db.airlines.create_index("code", unique=True)
    await db.aircraft.create_index("registration", unique=True)
    await db.aircraft.create_index("airline_id")
    await db.airports.create_index("iata", unique=True)
    await db.terminals.create_index("code", unique=True)
    await db.gates.create_index("code", unique=True)
    await db.maintenance.create_index([("aircraft_id", ASCENDING), ("start", ASCENDING)])
    await db.flights.create_index([("flight_number", ASCENDING), ("scheduled_time", ASCENDING)], unique=True)
    await db.flights.create_index([("scheduled_time", ASCENDING), ("direction", ASCENDING)])
    await db.flights.create_index([("gate_id", ASCENDING), ("scheduled_time", ASCENDING)])
    await db.flights.create_index([("aircraft_id", ASCENDING), ("scheduled_time", ASCENDING)])
    await db.flights.create_index([("crew.employee_id", ASCENDING), ("scheduled_time", ASCENDING)])
    await db.employees.create_index("email", unique=True)
    await db.employees.create_index([("department", ASCENDING), ("last_name", ASCENDING)])
    await db.employees.create_index("certifications.expires_at")
    await db.shifts.create_index([("employee_id", ASCENDING), ("start", ASCENDING)])
    await db.shifts.create_index([("start", ASCENDING), ("status", ASCENDING)])
    await db.products.create_index([("shop_id", ASCENDING), ("sku", ASCENDING)], unique=True)
    await db.products.create_index([("name", TEXT), ("sku", TEXT)], default_language="none")
    await db.sales.create_index([("shop_id", ASCENDING), ("ts", DESCENDING)])


@asynccontextmanager
async def lifespan(app: FastAPI):
    for attempt in range(30):
        try:
            await create_indexes()
            await run_in_threadpool(create_tables)
            break
        except Exception as e:  # noqa: BLE001
            log.warning("Duomenų bazės dar nepasiruošusios (%s), bandoma dar kartą...", e)
            await asyncio.sleep(2)
    yield


app = FastAPI(
    title="Oro uosto vidinė sistema – API",
    description="Reisų tvarkaraščiai, vartai, orlaiviai, darbuotojai ir pamainos, parduotuvės, analitika.\n\n"
                "Prisijunkite per `POST /api/auth/login`, gautą `token` įveskite paspaudę **Authorize**.",
    version="1.0.0",
    docs_url="/api/docs",
    redoc_url="/api/redoc",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["X-Cache"])

for r in (auth, infrastructure, flights, staff, shops, reports):
    app.include_router(r.router)


@app.get("/api/health", tags=["Sistema"], summary="Visų duomenų bazių būsena")
async def health():
    status = {}
    for name, check in {
        "mongodb": lambda: db.command("ping"),
        "redis": lambda: redis.ping(),
        "clickhouse": lambda: query("SELECT 1 AS ok"),
    }.items():
        try:
            await check()
            status[name] = "ok"
        except Exception as e:  # noqa: BLE001
            status[name] = f"klaida: {e}"
    return status


@app.get("/api/search", tags=["Sistema"], summary="Bendra paieška: reisai, darbuotojai, parduotuvės, prekės")
async def search(q: str, _=Depends(current_user)):
    rx = {"$regex": re.escape(q), "$options": "i"}
    flights_ = await db.flights.find({"$or": [{"flight_number": rx}, {"other_city": rx}]},
                                     {"flight_number": 1, "scheduled_time": 1, "other_city": 1, "status": 1,
                                      "direction": 1}).sort("scheduled_time", -1).limit(10).to_list()
    employees = await db.employees.find({"$or": [{"first_name": rx}, {"last_name": rx}, {"email": rx}]},
                                        {"first_name": 1, "last_name": 1, "position": 1}).limit(10).to_list()
    shops_ = await db.shops.find({"name": rx}, {"name": 1, "terminal_code": 1}).limit(10).to_list()
    products = await db.products.find({"name": rx}, {"name": 1, "price": 1, "shop_id": 1}).limit(10).to_list()
    return clean({"flights": flights_, "employees": employees, "shops": shops_, "products": products})
