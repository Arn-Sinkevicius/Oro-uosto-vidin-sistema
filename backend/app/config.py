import os

MONGO_URL = os.getenv("MONGO_URL", "mongodb://localhost:27017")
MONGO_DB = os.getenv("MONGO_DB", "airport")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CH_HOST = os.getenv("CH_HOST", "localhost")
CH_PORT = int(os.getenv("CH_PORT", "8123"))
CH_USER = os.getenv("CH_USER", "airport")
CH_PASSWORD = os.getenv("CH_PASSWORD", "airport")
CH_DB = os.getenv("CH_DB", "airport")

SESSION_TTL = 8 * 3600          # prisijungimo sesijos galiojimas (s)
BOARD_CACHE_TTL = 60            # švieslentės cache (s)
REPORT_CACHE_TTL = 300          # ataskaitų cache (s)
DASHBOARD_CACHE_TTL = 30
# Demonstracijai: kiek ms laikyti Redis užraktą (kad būtų galima parodyti lygiagretų konfliktą)
LOCK_DEMO_HOLD_MS = int(os.getenv("LOCK_DEMO_HOLD_MS", "0"))
