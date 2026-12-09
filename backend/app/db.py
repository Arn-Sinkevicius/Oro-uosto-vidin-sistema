import clickhouse_connect
import redis.asyncio as aioredis
from pymongo import AsyncMongoClient

from . import config

mongo = AsyncMongoClient(config.MONGO_URL)
db = mongo[config.MONGO_DB]
redis = aioredis.from_url(config.REDIS_URL, decode_responses=True)

_ch = None


def ch():
    """ClickHouse klientas (sinchroninis, kviečiamas per threadpool)."""
    global _ch
    if _ch is None:
        _ch = clickhouse_connect.get_client(
            host=config.CH_HOST, port=config.CH_PORT, username=config.CH_USER,
            password=config.CH_PASSWORD, database=config.CH_DB,
            autogenerate_session_id=False,
        )
    return _ch
