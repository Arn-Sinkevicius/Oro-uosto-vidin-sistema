"""Analitinių įvykių kaupimas ClickHouse duomenų bazėje."""
import logging
from datetime import datetime

from starlette.concurrency import run_in_threadpool

from .db import ch

log = logging.getLogger("events")

EPOCH = datetime(1970, 1, 1)

# lentelė -> [(stulpelis, CH tipas, numatytoji reikšmė)]
TABLES = {
    "flight_events": [
        ("ts", "DateTime", EPOCH),
        ("flight_id", "String", ""),
        ("flight_number", "LowCardinality(String)", ""),
        ("airline_code", "LowCardinality(String)", ""),
        ("direction", "LowCardinality(String)", ""),
        ("event", "LowCardinality(String)", ""),       # created | status_change | gate_assigned | completed | cancelled
        ("status", "LowCardinality(String)", ""),
        ("terminal", "LowCardinality(String)", ""),
        ("gate", "LowCardinality(String)", ""),
        ("other_airport", "LowCardinality(String)", ""),
        ("scheduled_time", "DateTime", EPOCH),
        ("delay_min", "Int32", 0),
        ("passengers", "UInt32", 0),
    ],
    "passenger_events": [
        ("ts", "DateTime", EPOCH),
        ("flight_id", "String", ""),
        ("flight_number", "LowCardinality(String)", ""),
        ("airline_code", "LowCardinality(String)", ""),
        ("checkpoint", "LowCardinality(String)", ""),  # security | boarding
        ("terminal", "LowCardinality(String)", ""),
        ("gate", "LowCardinality(String)", ""),
        ("wait_sec", "UInt32", 0),
    ],
    "sales": [
        ("ts", "DateTime", EPOCH),
        ("sale_id", "String", ""),
        ("shop_id", "String", ""),
        ("shop_name", "LowCardinality(String)", ""),
        ("category", "LowCardinality(String)", ""),
        ("terminal", "LowCardinality(String)", ""),
        ("product_id", "String", ""),
        ("product_name", "String", ""),
        ("quantity", "UInt32", 0),
        ("unit_price", "Float64", 0.0),
        ("amount", "Float64", 0.0),
    ],
    "staff_events": [
        ("ts", "DateTime", EPOCH),
        ("employee_id", "String", ""),
        ("employee_name", "String", ""),
        ("department", "LowCardinality(String)", ""),
        ("position", "LowCardinality(String)", ""),
        ("event", "LowCardinality(String)", ""),       # login | check_in | check_out
        ("shift_id", "String", ""),
        ("hours", "Float64", 0.0),
    ],
}

ORDER_BY = {
    "flight_events": "(event, ts)",
    "passenger_events": "(checkpoint, ts)",
    "sales": "(shop_id, ts)",
    "staff_events": "(event, ts)",
}


def create_tables():
    client = ch()
    for name, cols in TABLES.items():
        cols_sql = ",\n  ".join(f"{c} {t}" for c, t, _ in cols)
        client.command(
            f"CREATE TABLE IF NOT EXISTS {name} (\n  {cols_sql}\n) ENGINE = MergeTree "
            f"PARTITION BY toYYYYMM(ts) ORDER BY {ORDER_BY[name]}"
        )


def insert_sync(table: str, rows: list[dict]):
    if not rows:
        return
    cols = TABLES[table]
    data = [[r.get(c) if r.get(c) is not None else d for c, _, d in cols] for r in rows]
    ch().insert(table, data, column_names=[c for c, _, _ in cols])


async def emit(table: str, *rows: dict):
    """Įrašo įvykį(-ius) į ClickHouse. Klaida analitikoje neturi sugadinti operacijos."""
    try:
        await run_in_threadpool(insert_sync, table, list(rows))
    except Exception as e:  # noqa: BLE001
        log.warning("Nepavyko įrašyti įvykio į %s: %s", table, e)


async def query(sql: str, params: dict | None = None) -> list[dict]:
    def _run():
        return list(ch().query(sql, parameters=params or {}).named_results())
    return await run_in_threadpool(_run)


def flight_event_row(flight: dict, event: str, ts: datetime, **extra) -> dict:
    row = {
        "ts": ts,
        "flight_id": str(flight.get("_id", "")),
        "flight_number": flight.get("flight_number"),
        "airline_code": flight.get("airline_code"),
        "direction": flight.get("direction"),
        "event": event,
        "status": flight.get("status"),
        "terminal": flight.get("terminal_code"),
        "gate": flight.get("gate_code"),
        "other_airport": flight.get("other_airport"),
        "scheduled_time": flight.get("scheduled_time"),
        "passengers": flight.get("passengers_expected") or 0,
    }
    row.update(extra)
    return row
