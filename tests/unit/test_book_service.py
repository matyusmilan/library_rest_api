"""
Unit tests for the book service layer.

The database session is mocked so these tests run entirely in memory
without touching SQLite or the network. Each test targets a single
business-logic branch.
"""

from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import IntegrityError

from app.exceptions import (
    BookHasActiveLoansError,
    BookNotFoundError,
    DuplicateIsbnError,
    TotalCopiesBelowLoansError,
)
from app.models.book import Book
from app.schemas.book import BookCreate, BookUpdate
from app.services.book_service import (
    create_book,
    delete_book,
    get_book,
    list_available_books,
    list_books,
    update_book,
)
from tests.unit.factories import make_book
from tests.unit.stubs import stub_lookups, stub_update_rowcount

# ---------------------------------------------------------------------------
# list_books
# ---------------------------------------------------------------------------


def _stub_page(query, books):
    """Make query.order_by().limit().offset().all() return the given books."""
    ordered = query.order_by.return_value
    ordered.limit.return_value.offset.return_value.all.return_value = books
    return ordered


def test_list_books_returns_the_requested_page(mock_db):
    books = [make_book(id=1), make_book(id=2, isbn="000")]
    ordered = _stub_page(mock_db.query.return_value, books)

    result = list_books(mock_db, limit=10, offset=20)

    assert result == books
    mock_db.query.assert_called_once_with(Book)
    ordered.limit.assert_called_once_with(10)
    ordered.limit.return_value.offset.assert_called_once_with(20)


def test_list_books_empty(mock_db):
    _stub_page(mock_db.query.return_value, [])

    assert list_books(mock_db, limit=50, offset=0) == []


def test_list_available_books_filters_on_available_copies(mock_db):
    books = [make_book(id=1)]
    filtered = mock_db.query.return_value.filter.return_value
    _stub_page(filtered, books)

    result = list_available_books(mock_db, limit=50, offset=0)

    assert result == books
    mock_db.query.return_value.filter.assert_called_once()


# ---------------------------------------------------------------------------
# get_book
# ---------------------------------------------------------------------------


def test_get_book_returns_the_book(mock_db):
    book = make_book(id=7)
    mock_db.query.return_value.filter.return_value.first.return_value = book

    assert get_book(mock_db, book_id=7) is book


def test_get_book_not_found_raises_not_found(mock_db):
    mock_db.query.return_value.filter.return_value.first.return_value = None

    with pytest.raises(BookNotFoundError):
        get_book(mock_db, book_id=99)


# ---------------------------------------------------------------------------
# create_book
# ---------------------------------------------------------------------------


def test_create_book_success(mock_db):
    mock_db.query.return_value.filter.return_value.first.return_value = None
    data = BookCreate(title="Clean Code", author="Robert C. Martin", isbn="978-0-13-235088-4")

    create_book(mock_db, data)

    mock_db.add.assert_called_once()
    mock_db.commit.assert_called_once()
    mock_db.refresh.assert_called_once()
    added_book = mock_db.add.call_args[0][0]
    assert added_book.isbn == data.isbn


def test_create_book_makes_all_copies_available(mock_db):
    mock_db.query.return_value.filter.return_value.first.return_value = None
    data = BookCreate(
        title="Clean Code", author="Robert C. Martin", isbn="978-0-13-235088-4", total_copies=5
    )

    create_book(mock_db, data)

    added_book = mock_db.add.call_args[0][0]
    assert added_book.total_copies == 5
    assert added_book.available_copies == 5


def test_create_book_duplicate_isbn_raises_conflict(mock_db):
    mock_db.query.return_value.filter.return_value.first.return_value = make_book()
    data = BookCreate(title="Clean Code", author="Robert C. Martin", isbn="978-0-13-235088-4")

    with pytest.raises(DuplicateIsbnError):
        create_book(mock_db, data)

    mock_db.add.assert_not_called()


# ---------------------------------------------------------------------------
# update_book
# ---------------------------------------------------------------------------


def _stub_book_and_isbn_owner(mock_db, book, isbn_owner=None):
    """get_book finds `book`; the duplicate-ISBN lookup finds `isbn_owner` (or nobody)."""
    query = mock_db.query.return_value
    query.filter.return_value.first.return_value = book
    query.filter.return_value.filter.return_value.first.return_value = isbn_owner


def test_update_book_changes_only_the_sent_fields(mock_db):
    book = make_book(title="Old title", author="Keep me")
    stub_lookups(mock_db, book=book)

    result = update_book(mock_db, 1, BookUpdate(title="New title"))

    assert (result.title, result.author) == ("New title", "Keep me")
    mock_db.execute.assert_not_called()  # the stock was not touched
    mock_db.commit.assert_called_once()


def test_update_book_isbn_owned_by_another_book_raises_conflict(mock_db):
    _stub_book_and_isbn_owner(mock_db, make_book(), isbn_owner=make_book(id=2))

    with pytest.raises(DuplicateIsbnError):
        update_book(mock_db, 1, BookUpdate(isbn="9780306406157"))

    mock_db.commit.assert_not_called()


def test_update_book_free_isbn_is_applied(mock_db):
    book = make_book()
    _stub_book_and_isbn_owner(mock_db, book, isbn_owner=None)

    update_book(mock_db, 1, BookUpdate(isbn="9780306406157"))

    assert book.isbn == "9780306406157"


def test_update_book_total_copies_runs_one_conditional_update(mock_db):
    stub_lookups(mock_db, book=make_book(total_copies=3, available_copies=1))
    stub_update_rowcount(mock_db, 1)

    update_book(mock_db, 1, BookUpdate(total_copies=5))

    mock_db.execute.assert_called_once()
    mock_db.commit.assert_called_once()


def test_update_book_total_copies_below_loans_raises_conflict_and_rolls_back(mock_db):
    stub_lookups(mock_db, book=make_book(total_copies=3, available_copies=1))
    stub_update_rowcount(mock_db, 0)

    with pytest.raises(TotalCopiesBelowLoansError):
        update_book(mock_db, 1, BookUpdate(title="New", total_copies=1))

    mock_db.rollback.assert_called_once()  # the title change is discarded too
    mock_db.commit.assert_not_called()


def test_update_book_not_found_raises_not_found(mock_db):
    stub_lookups(mock_db, book=None)

    with pytest.raises(BookNotFoundError):
        update_book(mock_db, 99, BookUpdate(title="New"))


# ---------------------------------------------------------------------------
# delete_book
# ---------------------------------------------------------------------------


def test_delete_book_removes_history_then_book_and_commits(mock_db):
    stub_lookups(mock_db, book=make_book())
    stub_update_rowcount(mock_db, 1)

    delete_book(mock_db, book_id=1)

    assert mock_db.execute.call_count == 2  # returned loans, then the book
    mock_db.commit.assert_called_once()


def test_delete_book_with_copies_on_loan_raises_conflict_and_rolls_back(mock_db):
    stub_lookups(mock_db, book=make_book(available_copies=0))
    stub_update_rowcount(mock_db, 0)  # the book row is still referenced by an active loan

    with pytest.raises(BookHasActiveLoansError):
        delete_book(mock_db, book_id=1)

    mock_db.rollback.assert_called_once()  # the history delete is undone as well
    mock_db.commit.assert_not_called()


def test_delete_book_stopped_by_the_foreign_key_raises_conflict_and_rolls_back(mock_db):
    stub_lookups(mock_db, book=make_book())
    # the first execute (returned loans) works, the conditional DELETE hits the foreign key
    mock_db.execute.side_effect = [MagicMock(), IntegrityError("DELETE", {}, Exception())]
    with pytest.raises(BookHasActiveLoansError) as error:
        delete_book(mock_db, book_id=1)

    assert str(error.value) == str(BookHasActiveLoansError(1))
    mock_db.rollback.assert_called_once()
    mock_db.commit.assert_not_called()


def test_delete_book_not_found_raises_not_found(mock_db):
    stub_lookups(mock_db, book=None)

    with pytest.raises(BookNotFoundError):
        delete_book(mock_db, book_id=99)

    mock_db.execute.assert_not_called()
