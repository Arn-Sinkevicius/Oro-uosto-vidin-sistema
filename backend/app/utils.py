from datetime import date, datetime, time, timedelta, timezone

from bson import ObjectId
from fastapi import HTTPException


def now() -> datetime:
    """Dabartinis laikas UTC (naive), kaip jį saugo MongoDB."""
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def naive_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.replace(microsecond=0)


def day_range(d: date) -> tuple[datetime, datetime]:
    start = datetime.combine(d, time.min)
    return start, start + timedelta(days=1)


def oid(value, name: str = "id") -> ObjectId:
    try:
        return ObjectId(value)
    except Exception:
        raise HTTPException(400, f"Neteisingas identifikatorius: {name}")


def clean(obj):
    """Mongo dokumentą paverčia JSON draugišku: _id -> id, ObjectId -> str."""
    if isinstance(obj, list):
        return [clean(x) for x in obj]
    if isinstance(obj, dict):
        return {("id" if k == "_id" else k): clean(v) for k, v in obj.items()}
    if isinstance(obj, ObjectId):
        return str(obj)
    return obj


async def get_or_404(coll, id_, what: str = "Įrašas") -> dict:
    doc = await coll.find_one({"_id": oid(id_)})
    if not doc:
        raise HTTPException(404, f"{what} nerastas")
    return doc
