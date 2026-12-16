from datetime import UTC, datetime

from opentelemetry import metrics, trace
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.exceptions import (
    AlreadyBorrowedByBorrowerError,
    LoanNotFoundError,
    NoCopiesAvailableError,
)
from app.models.book import Book
from app.models.loan import Loan
from app.services.book_service import get_book
from app.services.borrower_service import get_borrower

tracer = trace.get_tracer(__name__)
meter = metrics.get_meter(__name__)


def create_borrowed_counter(meter: metrics.Meter) -> metrics.Counter:
    """Tracks how many times a book has been successfully borrowed.

    This is the most business-critical operation: it drives inventory decisions,
    capacity planning, and SLA alerting (e.g. alert if borrow rate drops unexpectedly).
    """
    return meter.create_counter(
        name="books.borrowed_total",  # pragma: no mutate, OTel lower-cases metric names
        description="Total number of successful book borrow operations",
        unit="1",
    )


books_borrowed_counter = create_borrowed_counter(meter)


def _open_loan(db: Session, book_id: int, borrower_id: int) -> None:
    """Insert an active loan; the partial unique index rejects a second one per borrower."""
    db.add(Loan(book_id=book_id, borrower_id=borrower_id))
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        # Either the unique index fired, or the book or borrower was deleted since we
        # looked them up (the foreign key fired). Look again to report the right one.
        get_book(db, book_id)
        get_borrower(db, borrower_id)
        raise AlreadyBorrowedByBorrowerError(book_id, borrower_id) from None


def _take_copy(db: Session, book_id: int) -> None:
    """Atomically decrement available copies; fails if none are left."""
    result = db.execute(
        update(Book)
        .where(Book.id == book_id, Book.available_copies > 0)
        .values(available_copies=Book.available_copies - 1)
    )
    if result.rowcount == 0:
        db.rollback()
        raise NoCopiesAvailableError(book_id)


def borrow_book(db: Session, book_id: int, borrower_id: int) -> Book:
    """Lend one copy of a book to a borrower.

    Copies are interchangeable, so a borrower is linked to the title, and may
    hold only one copy of it at a time. The loan insert and the copy decrement
    commit together or not at all.

    The span covers the whole write path so latency and failures are visible
    per outcome (a raised domain error marks the span as ERROR). The counter
    is incremented only on success, so dashboards reflect real borrows.
    """
    with tracer.start_as_current_span("book.borrow") as span:
        span.set_attribute("book.id", book_id)
        span.set_attribute("borrower.id", borrower_id)

        book = get_book(db, book_id)
        get_borrower(db, borrower_id)

        _open_loan(db, book_id, borrower_id)
        _take_copy(db, book_id)
        db.commit()
        db.refresh(book)

        books_borrowed_counter.add(1, {"book.id": str(book_id), "borrower.id": str(borrower_id)})
        span.set_attribute("book.title", book.title)

        return book


def return_book(db: Session, book_id: int, borrower_id: int) -> Book:
    """Take back the borrower's copy and make it available again.

    Closing the loan is conditional on it still being active, so a repeated
    return fails instead of incrementing the available copies twice.
    """
    book = get_book(db, book_id)
    get_borrower(db, borrower_id)

    closed = db.execute(
        update(Loan)
        .where(
            Loan.book_id == book_id,
            Loan.borrower_id == borrower_id,
            Loan.returned_at.is_(None),
        )
        .values(returned_at=datetime.now(UTC))
    )
    if closed.rowcount == 0:
        raise LoanNotFoundError(book_id, borrower_id)

    db.execute(
        update(Book).where(Book.id == book_id).values(available_copies=Book.available_copies + 1)
    )
    db.commit()
    db.refresh(book)
    return book


def list_borrower_loans(db: Session, borrower_id: int, limit: int, offset: int) -> list[Loan]:
    """Return a borrower's loans, active and returned, newest first.

    Raises BorrowerNotFoundError if the borrower does not exist. The id grows with every
    new loan, so descending id is newest first and the order is deterministic. A loan
    added between two page requests shifts the later pages by one (offset paging).
    """
    get_borrower(db, borrower_id)
    return (
        db.query(Loan)
        .filter(Loan.borrower_id == borrower_id)
        .order_by(Loan.id.desc())
        .limit(limit)
        .offset(offset)
        .all()
    )


def get_borrowed_books(db: Session, borrower_id: int) -> list[Book]:
    """Return the books a borrower currently has. Raises BorrowerNotFoundError if missing."""
    get_borrower(db, borrower_id)
    return (
        db.query(Book)
        .join(Loan, Loan.book_id == Book.id)  # pragma: no mutate, the only foreign key gives this
        .filter(Loan.borrower_id == borrower_id, Loan.returned_at.is_(None))
        .all()
    )
