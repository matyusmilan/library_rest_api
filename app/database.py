import os
import sqlite3
from collections.abc import Generator

from fastapi import Request
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

DATABASE_URL_VARIABLE = "LIBRARY_DATABASE_URL"
DEFAULT_DATABASE_URL = "sqlite:///./library.db"


def get_database_url() -> str:
    return os.environ.get(DATABASE_URL_VARIABLE, DEFAULT_DATABASE_URL)


@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, connection_record) -> None:
    """SQLite ignores foreign keys unless this pragma is set on every connection."""
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def _connect_args(url: str) -> dict:
    # SQLite connections are used from FastAPI's worker threads.
    return {"check_same_thread": False} if url.startswith("sqlite") else {}


engine = create_engine(get_database_url(), connect_args=_connect_args(get_database_url()))


class Base(DeclarativeBase):
    pass


def create_session_factory(bind: Engine) -> sessionmaker[Session]:
    return sessionmaker(autocommit=False, autoflush=False, bind=bind)


def get_db(request: Request) -> Generator[Session, None, None]:
    """FastAPI dependency that provides a session on the engine of the running app."""
    db = request.app.state.session_factory()
    try:
        yield db
    finally:
        db.close()
