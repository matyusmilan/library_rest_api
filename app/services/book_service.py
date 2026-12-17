from sqlalchemy import delete, exists, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Query, Session

from app.exceptions import (
    BookHasActiveLoansError,
    BookNotFoundError,
    DuplicateIsbnError,
    TotalCopiesBelowLoansError,
)
from app.models.book import Book
from app.models.loan import Loan
from app.schemas.book import BookCreate, BookUpdate


def _page(query: Query[Book], limit: int, offset: int) -> list[Book]:
    # Ordering by id keeps pages stable between requests.
    # Without order_by SQLite returns rowid order anyway, so only the PostgreSQL run catches its
    # removal (test_updated_rows_keep_their_place_in_id_order); mutmut runs on SQLite only.
    # It is still needed: other databases (PostgreSQL) give no order without it.
    ordered = query.order_by(Book.id)  # pragma: no mutate
    return ordered.limit(limit).offset(offset).all()


def list_books(db: Session, limit: int, offset: int) -> list[Book]:
    return _page(db.query(Book), limit, offset)


def list_available_books(db: Session, limit: int, offset: int) -> list[Book]:
    """List the books that have at least one copy available to borrow."""
    return _page(db.query(Book).filter(Book.available_copies > 0), limit, offset)


def _ensure_isbn_free(db: Session, isbn: str, owner_id: int | None = None) -> None:
    """Raise DuplicateIsbnError if another book (not `owner_id`) already has this ISBN."""
    query = db.query(Book)  # pragma: no mutate, the filter below names the table
    query = query.filter(Book.isbn == isbn)
    if owner_id is not None:
        query = query.filter(Book.id != owner_id)
    if query.first() is not None:
        raise DuplicateIsbnError(isbn)


def create_book(db: Session, data: BookCreate) -> Book:
    """Add a new book. Raises DuplicateIsbnError if the ISBN exists."""
    _ensure_isbn_free(db, data.isbn)
    book = Book(
        title=data.title,
        author=data.author,
        isbn=data.isbn,
        total_copies=data.total_copies,
        available_copies=data.total_copies,
    )
    db.add(book)
    db.commit()
    db.refresh(book)
    return book


def get_book(db: Session, book_id: int) -> Book:
    """Return a book by ID. Raises BookNotFoundError if missing."""
    book = db.query(Book).filter(Book.id == book_id).first()
    if book is None:
        raise BookNotFoundError(book_id)
    return book


def _set_total_copies(db: Session, book: Book, new_total: int) -> None:
    """Resize the stock atomically; the available copies move by the same amount.

    The WHERE clause refuses a total below the number of copies currently on loan.
    """
    on_loan = book.total_copies - book.available_copies
    result = db.execute(
        update(Book)
        .where(Book.id == book.id, Book.total_copies - Book.available_copies <= new_total)
        .values(
            total_copies=new_total,
            available_copies=Book.available_copies + (new_total - Book.total_copies),
        )
        .execution_options(synchronize_session=False)  # pragma: no mutate, None is treated as False
    )
    if result.rowcount == 0:
        db.rollback()
        raise TotalCopiesBelowLoansError(book.id, on_loan)


def update_book(db: Session, book_id: int, data: BookUpdate) -> Book:
    """Apply the fields that were sent.

    Raises BookNotFoundError, DuplicateIsbnError, or TotalCopiesBelowLoansError.
    """
    book = get_book(db, book_id)
    changes = data.model_dump(exclude_unset=True)
    new_total = changes.pop("total_copies", None)

    if "isbn" in changes:
        _ensure_isbn_free(db, changes["isbn"], owner_id=book_id)
    for field, value in changes.items():
        setattr(book, field, value)
    if new_total is not None:
        _set_total_copies(db, book, new_total)

    db.commit()
    db.refresh(book)
    return book


def delete_book(db: Session, book_id: int) -> None:
    """Delete a book together with its returned-loan history.

    Raises BookNotFoundError, or BookHasActiveLoansError while any copy is on loan.
    The returned loans go first (foreign key); after that any loan row left is an
    active one, so the conditional DELETE of the book fails exactly when copies are out.
    Everything runs in one transaction and is rolled back on failure.
    """
    get_book(db, book_id)
    db.execute(
        delete(Loan)
        .where(Loan.book_id == book_id, Loan.returned_at.is_not(None))
        .execution_options(synchronize_session=False)  # pragma: no mutate, None is treated as False
    )
    try:
        result = db.execute(
            delete(Book)
            .where(Book.id == book_id, ~exists().where(Loan.book_id == Book.id))
            .execution_options(
                synchronize_session=False  # pragma: no mutate, None is treated as False
            )
        )
    except IntegrityError:
        # PostgreSQL: a loan committed after this statement's snapshot, so NOT EXISTS
        # did not see it and the foreign key stopped the DELETE instead.
        db.rollback()
        raise BookHasActiveLoansError(book_id) from None
    if result.rowcount == 0:
        db.rollback()
        raise BookHasActiveLoansError(book_id)
    db.commit()
