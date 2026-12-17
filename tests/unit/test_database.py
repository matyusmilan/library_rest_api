"""Unit tests for the production database module: the get_db dependency and the URL setting.

Integration tests replace get_db with an in-memory override, so these tests
are the only place where the real dependency is exercised.
"""

from unittest.mock import MagicMock, patch

import pytest

from app.database import get_database_url, get_db


def test_get_db_yields_session_and_closes_it():
    session = MagicMock()
    with patch("app.database.SessionLocal", return_value=session):
        dependency = get_db()

        assert next(dependency) is session
        session.close.assert_not_called()

        with pytest.raises(StopIteration):
            next(dependency)

    session.close.assert_called_once()


def test_get_db_closes_session_when_request_fails():
    session = MagicMock()
    with patch("app.database.SessionLocal", return_value=session):
        dependency = get_db()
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
