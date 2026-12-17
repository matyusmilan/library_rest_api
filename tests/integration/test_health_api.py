"""Liveness and readiness endpoints."""

from sqlalchemy.exc import OperationalError

from app.database import get_db
from tests.support.problems import assert_problem


def test_liveness_returns_ok(health_client):
    response = health_client.check_liveness()

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_returns_ok_when_the_database_answers(health_client):
    response = health_client.check_readiness()

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_returns_503_problem_when_the_database_is_down(client, health_client):
    class BrokenSession:
        def execute(self, *args, **kwargs):
            raise OperationalError("SELECT 1", {}, Exception("secret internal detail"))

        def close(self):
            pass

    client.app.dependency_overrides[get_db] = lambda: BrokenSession()

    response = health_client.check_readiness()

    body = assert_problem(response, 503)
    assert body["title"] == "Service Unavailable"
    assert body["detail"] == "The database is not reachable."
    assert "secret internal detail" not in response.text


def test_liveness_does_not_touch_the_database(client, health_client):
    def unreachable_database():
        raise AssertionError("liveness must not open a session")
        yield  # pragma: no cover - makes this a generator, as FastAPI expects

    client.app.dependency_overrides[get_db] = unreachable_database

    assert health_client.check_liveness().status_code == 200
