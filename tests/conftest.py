"""
Shared fixtures for the API test suites (integration, security, concurrency, e2e).

Each test gets a fresh in-memory SQLite database and a FastAPI TestClient
wired to it, so tests are fully isolated from each other and from the
development database. A suite that needs another backend overrides the `client`
fixture in its own module or conftest; the clients and arrange fixtures follow it.

Every test is marked after the folder it lives in (`unit`, `integration`, `security`,
`concurrency`, `e2e`), so a suite can be selected with `-m`.
"""

import os
from collections.abc import Callable, Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import create_app
from tests.support.builders import book_payload, borrower_payload
from tests.support.clients import BookClient, BorrowerClient, HealthClient

TEST_DATABASE_URL = "sqlite://"  # pure in-memory, no file
POSTGRES_URL_VARIABLE = "LIBRARY_TEST_POSTGRES_URL"  # CI sets it to a service container
SUITES = {"unit", "integration", "security", "concurrency", "e2e"}
TESTS_ROOT = Path(__file__).parent


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        suite = item.path.relative_to(TESTS_ROOT).parts[0]
        if suite in SUITES:
            item.add_marker(getattr(pytest.mark, suite))


@pytest.fixture(scope="session")
def postgres_url() -> Generator[str, None, None]:
    """URL of a PostgreSQL server: from the environment (CI service) or a Testcontainers one.

    Skips the test when neither is available, so a machine without Docker still passes.
    """
    url = os.environ.get(POSTGRES_URL_VARIABLE)
    if url:
        yield url
        return
    try:
        from testcontainers.community.postgres import PostgresContainer

        container = PostgresContainer("postgres:17", driver="psycopg")
        container.start()
    except Exception as error:  # Docker missing or not running
        pytest.skip(f"PostgreSQL is not available: {error}")
    try:
        yield container.get_connection_url()
    finally:
        container.stop()


@pytest.fixture
def client() -> TestClient:
    """
    Provide a TestClient backed by a fresh in-memory SQLite database.
    The app's lifespan creates the tables on startup; they are dropped after the test.
    """
    engine = create_engine(
        TEST_DATABASE_URL,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,  # single connection shared across threads
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app(configure_telemetry=False, db_engine=engine)
    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as c:
        yield c

    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def book_client(client: TestClient) -> BookClient:
    return BookClient(client)


@pytest.fixture
def borrower_client(client: TestClient) -> BorrowerClient:
    return BorrowerClient(client)


@pytest.fixture
def health_client(client: TestClient) -> HealthClient:
    return HealthClient(client)


# The fixtures below are for arranging a test. They assert that the step worked, so a broken
# setup fails loudly. The behaviour under test is called through the clients instead, which
# return the raw response for the test to check.


@pytest.fixture
def make_book(book_client: BookClient) -> Callable[..., dict]:
    """Create a book with unique valid data; `make_book(total_copies=3)` overrides fields."""

    def make(**overrides: object) -> dict:
        response = book_client.create_book(book_payload(**overrides))
        assert response.status_code == 201, response.text
        return response.json()

    return make


@pytest.fixture
def make_borrower(borrower_client: BorrowerClient) -> Callable[..., dict]:
    """Register a borrower with a unique e-mail; fields can be overridden."""

    def make(**overrides: object) -> dict:
        response = borrower_client.create_borrower(borrower_payload(**overrides))
        assert response.status_code == 201, response.text
        return response.json()

    return make


@pytest.fixture
def lend(book_client: BookClient) -> Callable[[dict, dict], dict]:
    """Lend a copy of `book` to `borrower`; returns the updated book."""

    def lend_copy(book: dict, borrower: dict) -> dict:
        response = book_client.borrow_book(book["id"], borrower["id"])
        assert response.status_code == 200, response.text
        return response.json()

    return lend_copy


@pytest.fixture
def give_back(book_client: BookClient) -> Callable[[dict, dict], dict]:
    """Take `borrower`'s copy of `book` back; returns the updated book."""

    def give_back_copy(book: dict, borrower: dict) -> dict:
        response = book_client.return_book(book["id"], borrower["id"])
        assert response.status_code == 200, response.text
        return response.json()

    return give_back_copy
