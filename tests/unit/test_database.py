"""Unit tests for the production database module: the get_db dependency and the URL setting.

The session factory comes from the running app (`app.state.session_factory`), so these tests
use a stand-in request.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.database import get_database_url, get_db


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
