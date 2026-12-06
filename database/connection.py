"""Engine, pooled sessions and transaction scope."""
import threading
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from config.settings import settings
from database.models import Base
from utils.logger import get_logger

log = get_logger("db")
_engine: Engine | None = None
_factory: sessionmaker | None = None
_lock = threading.Lock()


def get_engine() -> Engine:
    global _engine, _factory
    with _lock:
        if _engine is None:
            url = settings.database_url
            kwargs: dict = {"pool_pre_ping": True}
            if not url.startswith("sqlite"):
                kwargs.update(
                    pool_size=settings.db_pool_size,
                    max_overflow=settings.db_max_overflow,
                    pool_recycle=1800,
                    pool_timeout=30,
                )
            _engine = create_engine(url, **kwargs)
            _factory = sessionmaker(bind=_engine, expire_on_commit=False)
        return _engine


@contextmanager
def session_scope() -> Iterator[Session]:
    """Commit on success, roll back on error, always release the connection."""
    get_engine()
    assert _factory is not None
    session = _factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# Columns added after the first release. create_all() only creates missing TABLES, so an existing
# database needs these added in place. (table, column, DDL type/default) - idempotent.
_ADDED_COLUMNS = [
    ("users", "role", "VARCHAR(16) NOT NULL DEFAULT 'user'"),
    ("conversations", "status", "VARCHAR(16) NOT NULL DEFAULT 'open'"),
]


def _migrate(engine: Engine) -> None:
    insp = inspect(engine)
    quote = engine.dialect.identifier_preparer.quote
    for table, column, ddl in _ADDED_COLUMNS:
        if not insp.has_table(table):
            continue
        if column in {c["name"] for c in insp.get_columns(table)}:
            continue
        with engine.begin() as conn:
            conn.execute(text(f"ALTER TABLE {quote(table)} ADD COLUMN {quote(column)} {ddl}"))
        log.info("Migrated: added %s.%s", table, column)


def init_db() -> None:
    engine = get_engine()
    Base.metadata.create_all(engine)
    _migrate(engine)
    log.info("Database initialised")


def check_connection() -> bool:
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:  # noqa: BLE001
        log.error("Database connection failed: %s", type(exc).__name__)
        return False
