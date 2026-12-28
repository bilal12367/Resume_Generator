#!/usr/bin/env python3
"""Idempotently migrates all application data from SQLite (`src/db/app.db`) into
a dedicated PostgreSQL database (`resume_app`) inside the `langfuse-postgres` container.

Usage:
  PYTHONPATH=src .venv/bin/python scripts/migrate_sqlite_to_postgres.py
  PYTHONPATH=src .venv/bin/python scripts/migrate_sqlite_to_postgres.py --target postgresql+psycopg://postgres:postgres@localhost:5432/resume_app
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_SRC_DIR = _PROJECT_ROOT / "src"
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from db.connection import (
    DEFAULT_DB_PATH,
    get_engine,
    init_db,
    normalize_database_url,
)
from entity.auth import AuthSessionEntity, UserEntity
from entity.jobs import (
    GeneratedResumePDFEntity,
    JobApplicationEntity,
    JobDescription,
    JobSummaryEntity,
    PortalCredentialEntity,
    UserResumeATSEntity,
)
from entity.user_data import UserApplicationProfileEntity, UserDataEntity

MODELS_IN_ORDER: tuple[type[Any], ...] = (
    UserEntity,
    AuthSessionEntity,
    UserDataEntity,
    UserApplicationProfileEntity,
    JobDescription,
    JobSummaryEntity,
    UserResumeATSEntity,
    GeneratedResumePDFEntity,
    PortalCredentialEntity,
    JobApplicationEntity,
)


def ensure_postgres_database_exists(target_url: str) -> None:
    url = make_url(target_url)
    db_name = url.database
    if not db_name:
        raise ValueError(f"Target database URL has no database name: {target_url}")

    admin_url = url.set(database="postgres")
    admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with admin_engine.connect() as conn:
            exists = conn.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"),
                {"name": db_name},
            ).scalar()
            if not exists:
                safe_ident = db_name.replace('"', '""')
                conn.execute(text(f'CREATE DATABASE "{safe_ident}"'))
                print(f"[INIT] Created PostgreSQL database '{db_name}'.")
            else:
                print(f"[INIT] PostgreSQL database '{db_name}' already exists.")
    finally:
        admin_engine.dispose()


def _clone_row(model: type[Any], row: Any) -> Any:
    data = {col.name: getattr(row, col.name) for col in model.__table__.columns}
    return model(**data)


def migrate_sqlite_to_postgres(sqlite_path: Path, target_url: str) -> dict[str, tuple[int, int]]:
    if not sqlite_path.exists():
        raise FileNotFoundError(f"Source SQLite DB not found: {sqlite_path}")

    normalized_target = normalize_database_url(target_url)
    ensure_postgres_database_exists(normalized_target)

    src_engine = get_engine(sqlite_path)
    init_db(src_engine)

    dst_engine = create_engine(normalized_target, pool_pre_ping=True)
    init_db(dst_engine)

    counts: dict[str, tuple[int, int]] = {}
    with Session(src_engine) as src_db, Session(dst_engine) as dst_db:
        for model in MODELS_IN_ORDER:
            table_name = model.__tablename__
            rows = src_db.query(model).all()
            for row in rows:
                dst_db.merge(_clone_row(model, row))
            dst_db.commit()
            dst_count = dst_db.query(model).count()
            counts[table_name] = (len(rows), dst_count)
            print(f"  - {table_name:28s}: source={len(rows):4d} -> postgres={dst_count:4d}")

    dst_engine.dispose()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate SQLite app.db to PostgreSQL resume_app DB")
    parser.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"Source SQLite file path (default: {DEFAULT_DB_PATH})",
    )
    parser.add_argument(
        "--target",
        type=str,
        default=os.getenv(
            "DATABASE_URL",
            "postgresql+psycopg://postgres:postgres@localhost:5432/resume_app",
        ),
        help="Target PostgreSQL SQLAlchemy URL",
    )
    args = parser.parse_args()

    print(f"Migrating SQLite '{args.source}' -> '{args.target}' ...")
    migrate_sqlite_to_postgres(args.source, args.target)
    print("Migration complete.")


if __name__ == "__main__":
    main()
