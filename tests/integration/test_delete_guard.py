"""
The conditional DELETE is a guard of its own, not a copy of the foreign key.

`delete_book` and `delete_borrower` remove a record only `WHERE NOT EXISTS` an active loan.
Normally the foreign key would stop a bad delete as well, so with it switched on the two guards
cannot be told apart. These tests switch the foreign key off (SQLite only) and check that the
conditional DELETE alone still keeps a record that has a loan.
"""

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.exceptions import BookHasActiveLoansError, BorrowerHasActiveLoansError
from app.models import Book, Borrower, Loan
from app.services.book_service import delete_book
from app.services.borrower_service import delete_borrower


@pytest.fixture
def session_with_an_active_loan():
    """A session on a database that does not enforce foreign keys, holding one active loan."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.execute(text("PRAGMA foreign_keys=OFF"))
        book = Book(title="T", author="A", isbn="9780132350884", total_copies=1, available_copies=0)
        borrower = Borrower(name="Alice", email="alice@example.com")
        session.add_all([book, borrower])
        session.flush()
        session.add(Loan(book_id=book.id, borrower_id=borrower.id, borrowed_at=datetime.now(UTC)))
        session.commit()
        assert session.execute(text("PRAGMA foreign_keys")).scalar() == 0
        yield session
    engine.dispose()


def test_delete_book_with_an_active_loan_is_refused_without_the_foreign_key(
    session_with_an_active_loan,
):
    session = session_with_an_active_loan
    book_id = session.query(Book).one().id

    with pytest.raises(BookHasActiveLoansError):
        delete_book(session, book_id)

    assert session.get(Book, book_id) is not None
    assert session.query(Loan).count() == 1


def test_delete_borrower_with_an_active_loan_is_refused_without_the_foreign_key(
    session_with_an_active_loan,
):
    session = session_with_an_active_loan
    borrower_id = session.query(Borrower).one().id

    with pytest.raises(BorrowerHasActiveLoansError):
        delete_borrower(session, borrower_id)

    assert session.get(Borrower, borrower_id) is not None
    assert session.query(Loan).count() == 1
