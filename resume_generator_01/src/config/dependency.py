from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from db.connection import get_engine, get_session_factory, init_db


def get_sql_session(db_path: Optional[str | Path] = None) -> Session:
    """Initializes tables if needed and returns a new SQLAlchemy Session."""
    init_db(get_engine(db_path))
    return get_session_factory(db_path)()
