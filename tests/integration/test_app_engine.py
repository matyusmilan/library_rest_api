"""`create_app(db_engine=...)` must serve requests from that engine, with no `get_db` override."""

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.main import create_app
from tests.support.builders import book_payload


def test_requests_use_the_engine_given_to_create_app():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    with TestClient(create_app(configure_telemetry=False, db_engine=engine)) as client:
        response = client.post("/books/", json=book_payload(title="Stored here"))
        assert response.status_code == 201

        with engine.connect() as connection:
            titles = connection.execute(text("SELECT title FROM books")).scalars().all()

    assert titles == ["Stored here"]
