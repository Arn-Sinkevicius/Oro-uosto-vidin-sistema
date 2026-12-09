"""Redis spartinančioji atmintis (cache) ir paskirstyti užraktai (locks)."""
import asyncio
import json
import secrets
from contextlib import asynccontextmanager
from datetime import date, datetime
from urllib.parse import urlencode

from bson import ObjectId
from fastapi import HTTPException

from . import config
from .db import redis


def _default(o):
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    if isinstance(o, ObjectId):
        return str(o)
    raise TypeError(f"Nepalaikomas tipas {type(o)}")


def make_key(prefix: str, **params) -> str:
    items = sorted((k, str(v)) for k, v in params.items() if v is not None)
    return f"{prefix}:{urlencode(items)}" if items else prefix


async def cached(key: str, ttl: int, producer):
    """Grąžina (duomenys, ar_iš_cache). Jei rakto nėra - apskaičiuoja ir išsaugo."""
    raw = await redis.get(key)
    if raw is not None:
        await redis.incr("stats:cache:hit")
        return json.loads(raw), True
    await redis.incr("stats:cache:miss")
    data = await producer()
    raw = json.dumps(data, default=_default)
    await redis.set(key, raw, ex=ttl)
    return json.loads(raw), False


async def invalidate(*patterns: str):
    for pattern in patterns:
        keys = [k async for k in redis.scan_iter(match=pattern, count=500)]
        if keys:
            await redis.delete(*keys)


_RELEASE = """
if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end
"""


@asynccontextmanager
async def redis_lock(name: str, ttl_ms: int = 10_000):
    """Paskirstytas užraktas: SET key token NX PX ttl. Užimtas -> HTTP 409."""
    key, token = f"lock:{name}", secrets.token_hex(8)
    if not await redis.set(key, token, nx=True, px=ttl_ms):
        raise HTTPException(409, "Resursą šiuo metu redaguoja kitas naudotojas, bandykite dar kartą")
    try:
        if config.LOCK_DEMO_HOLD_MS:
            await asyncio.sleep(config.LOCK_DEMO_HOLD_MS / 1000)
        yield
    finally:
        await redis.eval(_RELEASE, 1, key, token)
