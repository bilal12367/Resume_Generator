from functools import lru_cache
import os
from pathlib import Path
from typing import Optional

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB_PATH = _PROJECT_ROOT / "src" / "db" / "app.db"
DEFAULT_APPLY_CHECKPOINT_DB_PATH = _PROJECT_ROOT / "src" / "db" / "apply_checkpoints.db"


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM entities in `src/entity/`."""


def normalize_database_url(raw_url: str) -> str:
    """Ensures Postgres URLs explicitly target the `psycopg` v3 SQLAlchemy dialect."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+psycopg://", 1)
    if url.startswith("postgresql://") and "+" not in url.split("://", 1)[0]:
        return url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


def get_database_url(db_path: Optional[str | Path] = None) -> str:
    """Resolves SQLite file URL (when `db_path` given or `DATABASE_URL` unset) or Postgres URL."""
    if db_path is not None:
        resolved = Path(db_path).resolve()
        resolved.parent.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{resolved}"

    env_url = os.getenv("DATABASE_URL", "").strip()
    if env_url:
        return normalize_database_url(env_url)

    DEFAULT_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{DEFAULT_DB_PATH.resolve()}"


@lru_cache(maxsize=8)
def _get_engine_cached(db_url: str) -> Engine:
    if db_url.startswith("sqlite:"):
        engine = create_engine(
            db_url,
            connect_args={"check_same_thread": False, "timeout": 30},
        )

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=30000")
            cursor.close()

        return engine

    return create_engine(db_url, pool_pre_ping=True)


def get_engine(db_path: Optional[str | Path] = None) -> Engine:
    """Returns a cached SQLAlchemy Engine for Postgres (`DATABASE_URL`) or SQLite."""
    return _get_engine_cached(get_database_url(db_path))


@lru_cache(maxsize=8)
def _get_session_factory_cached(db_url: str) -> sessionmaker[Session]:
    engine = _get_engine_cached(db_url)
    return sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def get_session_factory(db_path: Optional[str | Path] = None) -> sessionmaker[Session]:
    """Returns a cached SQLAlchemy sessionmaker bound to the active database engine."""
    return _get_session_factory_cached(get_database_url(db_path))


_INITIALIZED_ENGINES: set[int] = set()

_OWNERSHIP_MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    ("user_data", "owner_user_id", "VARCHAR(64)"),
    ("user_application_profiles", "owner_user_id", "VARCHAR(64)"),
    ("job_descriptions", "created_by_user_id", "VARCHAR(64)"),
    ("user_resume_ats", "owner_user_id", "VARCHAR(64)"),
    ("generated_resume_pdfs", "owner_user_id", "VARCHAR(64)"),
    ("portal_credentials", "owner_user_id", "VARCHAR(64)"),
    ("job_applications", "owner_user_id", "VARCHAR(64)"),
)


def _ensure_auth_columns(engine: Engine) -> None:
    """Safely adds ownership columns and indexes to existing SQLite/Postgres tables if missing."""
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table_name, col_name, col_type in _OWNERSHIP_MIGRATIONS:
            if table_name not in existing_tables:
                continue
            cols = {col["name"] for col in inspector.get_columns(table_name)}
            if col_name not in cols:
                conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}"))
            conn.execute(
                text(
                    f"CREATE INDEX IF NOT EXISTS ix_{table_name}_{col_name} "
                    f"ON {table_name} ({col_name})"
                )
            )


def init_db(engine: Optional[Engine] = None) -> None:
    """Creates all tables and applies idempotent ownership column migrations."""
    import entity  # noqa: F401  # Ensure entity models are registered on Base.metadata

    target_engine = engine or get_engine()
    eng_id = id(target_engine)
    if eng_id in _INITIALIZED_ENGINES:
        return
    Base.metadata.create_all(bind=target_engine)
    _ensure_auth_columns(target_engine)
    _INITIALIZED_ENGINES.add(eng_id)
