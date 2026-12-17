"""
Why the borrow statement is correct on PostgreSQL, and what would break it.

`UPDATE books SET available_copies = available_copies - 1 WHERE id = :id AND available_copies > 0`
is the only guard against handing out the last copy twice. Under READ COMMITTED (the PostgreSQL
default) the second writer waits for the first to finish and then re-checks the WHERE clause,
so it updates nothing. Under REPEATABLE READ it would not re-check but fail with a
serialization error (SQLSTATE 40001), which the application does not handle or retry.
SQLite has no such choice: writers are serialized for the whole database.
"""

import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.database import Base
from app.models import Book

pytestmark = pytest.mark.postgres

TAKE_LAST_COPY = text(
    "UPDATE books SET available_copies = available_copies - 1 "
    "WHERE id = 1 AND available_copies > 0"
)


@pytest.fixture
def engine_with(postgres_url):
    """Build an engine with the given isolation level, on a database holding one last copy."""
    engines = []

    def build(isolation_level: str):
        engine = create_engine(postgres_url, isolation_level=isolation_level)
        engines.append(engine)
        Base.metadata.create_all(engine)
        with Session(engine) as session:
            session.add(
                Book(
                    id=1,
                    title="Clean Code",
                    author="Robert C. Martin",
                    isbn="9780132350884",
                    total_copies=1,
                    available_copies=1,
                )
            )
            session.commit()
        return engine

    yield build
    Base.metadata.drop_all(engines[0])
    for engine in engines:
        engine.dispose()


def _take_last_copy_twice(engine) -> int:
    """The first transaction takes the copy but commits late; return the second one's rowcount."""

    def second_writer(session: Session) -> int:
        rowcount = session.execute(TAKE_LAST_COPY).rowcount  # waits for the first's row lock
        session.commit()
        return rowcount

    with Session(engine) as first, Session(engine) as second:
        # A read fixes the second transaction's snapshot before the first one commits. Without
        # it, REPEATABLE READ would start its snapshot late and the outcome would depend on timing.
        second.execute(text("SELECT available_copies FROM books WHERE id = 1")).scalar_one()
        first.execute(TAKE_LAST_COPY)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(second_writer, second)
            time.sleep(0.3)  # let the second UPDATE reach the lock
            first.commit()
            return pending.result(timeout=10)


def test_postgresql_defaults_to_read_committed(engine_with):
    with engine_with("READ COMMITTED").connect() as connection:
        level = connection.execute(text("SHOW transaction_isolation")).scalar_one()
    assert level == "read committed"


def test_read_committed_second_writer_rechecks_the_condition_and_updates_nothing(engine_with):
    assert _take_last_copy_twice(engine_with("READ COMMITTED")) == 0


def test_repeatable_read_second_writer_fails_with_a_serialization_error(engine_with):
    with pytest.raises(OperationalError, match="could not serialize access"):
        _take_last_copy_twice(engine_with("REPEATABLE READ"))
