from functools import lru_cache
from pathlib import Path
from typing import Optional

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = _PROJECT_ROOT / "src" / "db" / "app.db"
DEFAULT_APPLY_CHECKPOINT_DB_PATH = _PROJECT_ROOT / "src" / "db" / "apply_checkpoints.db"


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM entities in `src/entity/`."""


@lru_cache(maxsize=4)
def _get_engine_cached(db_path_str: str) -> Engine:
    db_path = Path(db_path_str)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

    return engine


def get_engine(db_path: str | Path = DEFAULT_DB_PATH) -> Engine:
    """Returns a cached SQLAlchemy Engine for the SQLite database."""
    return _get_engine_cached(str(Path(db_path).resolve()))


@lru_cache(maxsize=4)
def _get_session_factory_cached(db_path_str: str) -> sessionmaker[Session]:
    engine = _get_engine_cached(db_path_str)
    return sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def get_session_factory(db_path: str | Path = DEFAULT_DB_PATH) -> sessionmaker[Session]:
    """Returns a cached SQLAlchemy sessionmaker bound to the SQLite engine."""
    return _get_session_factory_cached(str(Path(db_path).resolve()))


def init_db(engine: Optional[Engine] = None) -> None:
    """Creates all tables registered on `Base.metadata`."""
    import entity  # noqa: F401  # Ensure entity models are registered on Base.metadata

    target_engine = engine or get_engine()
    Base.metadata.create_all(bind=target_engine)
