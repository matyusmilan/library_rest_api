"""Unit tests for the readiness check: it asks the database a trivial question."""

import pytest
from sqlalchemy.exc import OperationalError

from app.services import health_service


def test_check_database_runs_a_trivial_query(mock_db):
    health_service.check_database(mock_db)

    [(statement,), _] = mock_db.execute.call_args
    assert str(statement) == "SELECT 1"


def test_check_database_lets_a_database_error_through(mock_db):
    mock_db.execute.side_effect = OperationalError("SELECT 1", {}, Exception("down"))

    with pytest.raises(OperationalError):
        health_service.check_database(mock_db)
