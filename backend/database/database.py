import logging
import math
import threading
import time
from pathlib import Path

from psycopg2 import pool

from backend.config import load_config, resolve_database_config_path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_CONFIG = PROJECT_ROOT / "config" / "config.ini"
database_config_path = resolve_database_config_path(DEFAULT_DATABASE_CONFIG)
config = load_config(str(database_config_path))["Database"]

maxconn = int(config.get("maxconn", 20))
acquisition_timeout = float(config.get("acquisition_timeout", 10))
if maxconn < 1 or not math.isfinite(acquisition_timeout) or acquisition_timeout <= 0:
    raise ValueError("Database maxconn and acquisition_timeout must be positive")

logger = logging.getLogger(__name__)
_pool_condition = threading.Condition()


class PoolAcquisitionTimeout(TimeoutError):
    """No pooled connection became available before the deadline."""


db_pool = pool.ThreadedConnectionPool(
    minconn=1,
    maxconn=maxconn,
    user=config["user"],
    password=config["password"],
    host=config["host"],
    port=config["port"],
    database=config["database"],
)


def get_db_conn():
    started = time.monotonic()
    deadline = started + acquisition_timeout
    with _pool_condition:
        while True:
            try:
                return db_pool.getconn()
            except pool.PoolError as exc:
                if str(exc) != "connection pool exhausted":
                    raise
                now = time.monotonic()
                remaining = deadline - now
                if remaining <= 0:
                    message = f"Timed out acquiring a database connection after {acquisition_timeout:g} seconds"
                    logger.error("%s (maxconn=%d, elapsed=%.3f seconds)",
                                 message, maxconn, now - started)
                    raise PoolAcquisitionTimeout(message) from exc
                _pool_condition.wait(remaining)


def put_db_conn(conn):
    with _pool_condition:
        try:
            db_pool.putconn(conn)
        finally:
            _pool_condition.notify_all()
