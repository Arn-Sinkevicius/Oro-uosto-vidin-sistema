"""Analitinės ataskaitos (ClickHouse) ir valdymo skydelis. Rezultatai saugomi Redis cache."""
from datetime import date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from .. import config
from ..auth import current_user, require
from ..cache import cached, make_key
from ..db import db, redis
from ..events import query
from ..utils import day_range, now

router = APIRouter(prefix="/api/reports", tags=["Ataskaitos"])
analyst = require("analyst", "dispatcher", "hr", "retail")

PERIOD_FN = {"day": "toDate", "week": "toMonday", "month": "toStartOfMonth"}


def date_params(date_from: date | None, date_to: date | None) -> dict:
    date_to = date_to or now().date()
    date_from = date_from or date_to - timedelta(days=29)
    if date_from > date_to:
        raise HTTPException(400, "date_from turi būti ne vėlesnė nei date_to")
    return {"d_from": datetime.combine(date_from, time.min),
            "d_to": datetime.combine(date_to + timedelta(days=1), time.min)}


async def run_report(response: Response, name: str, sql: str, params: dict, **key_params):
    key = make_key(f"report:{name}", **key_params, f=params["d_from"].date(), t=params["d_to"].date())

    async def produce():
        return await query(sql, params)

    rows, hit = await cached(key, config.REPORT_CACHE_TTL, produce)
    response.headers["X-Cache"] = "HIT" if hit else "MISS"
    return {"report": name, "from": params["d_from"].date(), "to": (params["d_to"] - timedelta(days=1)).date(),
            "cached": hit, "rows": rows}


RANGE = "ts >= {d_from:DateTime} AND ts < {d_to:DateTime}"


@router.get("/flights", summary="Įvykdyti ir atšaukti reisai per laikotarpį (diena / savaitė / mėnuo)")
async def flights_per_period(response: Response, period: str = Query("day", pattern="^(day|week|month)$"),
                             date_from: date | None = None, date_to: date | None = None, _=Depends(analyst)):
    p = date_params(date_from, date_to)
    sql = f"""
        SELECT {PERIOD_FN[period]}(ts) AS period, direction,
               countIf(event = 'completed') AS operated, countIf(event = 'cancelled') AS cancelled,
               sumIf(passengers, event = 'completed') AS passengers
        FROM flight_events WHERE event IN ('completed', 'cancelled') AND {RANGE}
        GROUP BY period, direction ORDER BY period, direction"""
    return await run_report(response, "flights", sql, p, period=period)


@router.get("/delays", summary="Vėlavimų statistika pagal aviakompaniją / dieną / kryptį / valandą")
async def delays(response: Response, group: str = Query("airline", pattern="^(airline|day|destination|hour|direction)$"),
                 date_from: date | None = None, date_to: date | None = None, _=Depends(analyst)):
    p = date_params(date_from, date_to)
    key = {"airline": "airline_code", "day": "toString(toDate(ts))", "destination": "other_airport",
           "hour": "toHour(scheduled_time)", "direction": "direction"}[group]
    sql = f"""
        SELECT {key} AS key, count() AS flights,
               round(avg(delay_min), 1) AS avg_delay_min,
               round(quantile(0.9)(delay_min), 0) AS p90_delay_min,
               max(delay_min) AS max_delay_min,
               round(100 * countIf(delay_min <= 15) / count(), 1) AS on_time_pct,
               sum(passengers) AS passengers
        FROM flight_events WHERE event = 'completed' AND {RANGE}
        GROUP BY key ORDER BY {"key" if group in ("day", "hour") else "avg_delay_min DESC"}"""
    return await run_report(response, "delays", sql, p, group=group)


@router.get("/gates", summary="Vartų apkrova: aptarnauti reisai ir vidutinis vėlavimas")
async def gate_usage(response: Response, date_from: date | None = None, date_to: date | None = None,
                     _=Depends(analyst)):
    p = date_params(date_from, date_to)
    sql = f"""
        SELECT terminal, gate, count() AS flights,
               round(count() / greatest(dateDiff('day', {{d_from:DateTime}}, {{d_to:DateTime}}), 1), 1) AS flights_per_day,
               round(avg(delay_min), 1) AS avg_delay_min, sum(passengers) AS passengers
        FROM flight_events WHERE event = 'completed' AND gate != '' AND {RANGE}
        GROUP BY terminal, gate ORDER BY flights DESC"""
    return await run_report(response, "gates", sql, p)


@router.get("/passenger-flow", summary="Keleivių srautas per saugumo patikrą / įlaipinimą")
async def passenger_flow(response: Response, checkpoint: str = Query("security", pattern="^(security|boarding)$"),
                         group: str = Query("hour", pattern="^(hour|day|weekday|terminal)$"),
                         date_from: date | None = None, date_to: date | None = None, _=Depends(analyst)):
    p = date_params(date_from, date_to) | {"cp": checkpoint}
    key = {"hour": "toHour(ts)", "day": "toString(toDate(ts))", "weekday": "toDayOfWeek(ts)",
           "terminal": "terminal"}[group]
    sql = f"""
        SELECT {key} AS key, count() AS passengers,
               round(count() / greatest(uniqExact(toDate(ts)), 1), 0) AS avg_per_day,
               round(avg(wait_sec) / 60, 1) AS avg_wait_min,
               round(quantile(0.95)(wait_sec) / 60, 1) AS p95_wait_min
        FROM passenger_events WHERE checkpoint = {{cp:String}} AND {RANGE}
        GROUP BY key ORDER BY key"""
    return await run_report(response, "passenger_flow", sql, p, checkpoint=checkpoint, group=group)


@router.get("/sales", summary="Pardavimai pagal parduotuvę / kategoriją / terminalą / dieną / valandą")
async def sales(response: Response, group: str = Query("shop", pattern="^(shop|category|terminal|day|hour)$"),
                date_from: date | None = None, date_to: date | None = None, _=Depends(analyst)):
    p = date_params(date_from, date_to)
    key = {"shop": "shop_name", "category": "category", "terminal": "terminal",
           "day": "toString(toDate(ts))", "hour": "toHour(ts)"}[group]
    sql = f"""
        SELECT {key} AS key, uniqExact(sale_id) AS sales, sum(quantity) AS items,
               round(sum(amount), 2) AS revenue,
               round(sum(amount) / uniqExact(sale_id), 2) AS avg_basket
        FROM sales WHERE {RANGE}
        GROUP BY key ORDER BY {"key" if group in ("day", "hour") else "revenue DESC"}"""
    return await run_report(response, "sales", sql, p, group=group)


@router.get("/top-products", summary="Perkamiausios prekės")
async def top_products(response: Response, limit: int = Query(10, ge=1, le=100),
                       date_from: date | None = None, date_to: date | None = None, _=Depends(analyst)):
    p = date_params(date_from, date_to) | {"limit": limit}
    sql = f"""
        SELECT product_name, shop_name, sum(quantity) AS quantity, round(sum(amount), 2) AS revenue
        FROM sales WHERE {RANGE}
        GROUP BY product_name, shop_name ORDER BY revenue DESC LIMIT {{limit:UInt32}}"""
    return await run_report(response, "top_products", sql, p, limit=limit)


@router.get("/staff-hours", summary="Išdirbtos darbuotojų valandos pagal skyrių / pareigas / dieną")
async def staff_hours(response: Response, group: str = Query("department", pattern="^(department|position|day)$"),
                      date_from: date | None = None, date_to: date | None = None, _=Depends(analyst)):
    p = date_params(date_from, date_to)
    key = {"department": "department", "position": "position", "day": "toString(toDate(ts))"}[group]
    sql = f"""
        SELECT {key} AS key, uniqExact(employee_id) AS employees, count() AS shifts,
               round(sum(hours), 1) AS total_hours, round(avg(hours), 2) AS avg_shift_hours,
               round(sum(hours) / uniqExact(employee_id), 1) AS hours_per_employee
        FROM staff_events WHERE event = 'check_out' AND {RANGE}
        GROUP BY key ORDER BY {"key" if group == "day" else "total_hours DESC"}"""
    return await run_report(response, "staff_hours", sql, p, group=group)


@router.get("/dashboard", summary="Šiandienos suvestinė (Mongo + ClickHouse + Redis, cache 30 s)")
async def dashboard(response: Response, _=Depends(current_user)):
    async def produce():
        t = now()
        start, end = day_range(t.date())
        by_status = await (await db.flights.aggregate([
            {"$match": {"scheduled_time": {"$gte": start, "$lt": end}}},
            {"$group": {"_id": {"direction": "$direction", "status": "$status"}, "count": {"$sum": 1}}},
        ])).to_list()
        flights: dict = {"departure": {}, "arrival": {}}
        for r in by_status:
            flights[r["_id"]["direction"]][r["_id"]["status"]] = r["count"]
        no_gate = await db.flights.count_documents({"scheduled_time": {"$gte": t, "$lt": t + timedelta(hours=24)},
                                                    "gate_id": None, "status": {"$ne": "cancelled"}})
        on_duty = await db.shifts.count_documents({"status": "in_progress"})
        expiring = await db.employees.count_documents({"status": "active", "certifications.expires_at":
                                                       {"$gte": t, "$lte": t + timedelta(days=30)}})
        sales_today = await query("SELECT round(sum(amount), 2) AS revenue, uniqExact(sale_id) AS sales "
                                  "FROM sales WHERE ts >= {d_from:DateTime}", {"d_from": start})
        pax_today = await query("SELECT count() AS c FROM passenger_events WHERE checkpoint = 'security' "
                                "AND ts >= {d_from:DateTime}", {"d_from": start})
        sessions = len([k async for k in redis.scan_iter(match="session:*", count=500)])
        hit = int(await redis.get("stats:cache:hit") or 0)
        miss = int(await redis.get("stats:cache:miss") or 0)
        return {
            "generated_at": t, "flights_today": flights, "flights_without_gate_24h": no_gate,
            "employees_on_duty": on_duty, "certifications_expiring_30d": expiring,
            "sales_today": sales_today[0] if sales_today else {}, "security_passengers_today": pax_today[0]["c"],
            "active_sessions": sessions,
            "cache": {"hits": hit, "misses": miss, "hit_rate_pct": round(100 * hit / max(hit + miss, 1), 1)},
        }

    data, hit = await cached("dashboard", config.DASHBOARD_CACHE_TTL, produce)
    response.headers["X-Cache"] = "HIT" if hit else "MISS"
    return data | {"cached": hit}
