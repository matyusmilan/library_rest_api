"""Unit tests for the production database module: the get_db dependency and the URL setting.

The session factory comes from the running app (`app.state.session_factory`), so these tests
use a stand-in request.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.database import Base, _connect_args, create_session_factory, get_database_url, get_db
from app.models import Book


def _request_with(session):
    state = SimpleNamespace(session_factory=lambda: session)
    return SimpleNamespace(app=SimpleNamespace(state=state))


def test_get_db_yields_session_and_closes_it():
    session = MagicMock()
    dependency = get_db(_request_with(session))
    assert next(dependency) is session
    session.close.assert_not_called()
    with pytest.raises(StopIteration):
        next(dependency)
    session.close.assert_called_once()


def test_get_db_closes_session_when_request_fails():
    session = MagicMock()
    dependency = get_db(_request_with(session))
    next(dependency)
    with pytest.raises(RuntimeError):
        dependency.throw(RuntimeError("request failed"))
    session.close.assert_called_once()


def test_database_url_defaults_to_the_local_sqlite_file(monkeypatch):
    monkeypatch.delenv("LIBRARY_DATABASE_URL", raising=False)

    assert get_database_url() == "sqlite:///./library.db"


def test_database_url_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("LIBRARY_DATABASE_URL", "sqlite:////tmp/other.db")

    assert get_database_url() == "sqlite:////tmp/other.db"


@pytest.fixture
def in_memory_engine():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def test_session_factory_binds_sessions_to_the_given_engine(in_memory_engine):
    with create_session_factory(in_memory_engine)() as session:
        assert session.get_bind() is in_memory_engine


def test_session_factory_does_not_flush_pending_objects_before_a_query(in_memory_engine):
    """The services decide when to write: a query must not flush half-built state."""
    with create_session_factory(in_memory_engine)() as session:
        session.add(
            Book(title="T", author="A", isbn="9780132350884", total_copies=1, available_copies=1)
        )

        assert session.autoflush is False
        assert session.query(Book).count() == 0


@pytest.mark.parametrize("url", ["sqlite://", "sqlite:///./library.db", "sqlite+pysqlite:///x.db"])
def test_sqlite_connections_may_be_used_from_other_threads(url):
    assert _connect_args(url) == {"check_same_thread": False}


@pytest.mark.parametrize(
    "url", ["postgresql+psycopg://u:p@localhost/db", "mysql://u:p@localhost/db"]
)
def test_other_databases_get_no_sqlite_connect_arguments(url):
    assert _connect_args(url) == {}
