"""
Unit tests for the loan service layer: borrowing, returning and listing a borrower's books.

The database session is mocked, so these tests check the decision logic and the order of the
calls. That the SQL really is atomic under concurrent requests is covered by
tests/concurrency/test_concurrency.py.
"""

from unittest.mock import patch

import pytest
from sqlalchemy.exc import IntegrityError

from app.exceptions import (
    AlreadyBorrowedByBorrowerError,
    BookNotFoundError,
    BorrowerNotFoundError,
    LoanNotFoundError,
    NoCopiesAvailableError,
)
from app.models.loan import Loan
from app.services.loan_service import (
    borrow_book,
    get_borrowed_books,
    list_borrower_loans,
    return_book,
)
from tests.unit.factories import make_book, make_borrower
from tests.unit.stubs import stub_lookups, stub_update_rowcount

# ---------------------------------------------------------------------------
# borrow_book
# ---------------------------------------------------------------------------


def test_borrow_book_success_opens_loan_and_commits(mock_db):
    book = make_book()
    stub_lookups(mock_db, book=book, borrower=make_borrower())
    stub_update_rowcount(mock_db, 1)

    with patch("app.services.loan_service.books_borrowed_counter") as mock_counter:
        result = borrow_book(mock_db, book_id=1, borrower_id=1)

    assert result is book
    loan = mock_db.add.call_args[0][0]
    assert isinstance(loan, Loan)
    assert (loan.book_id, loan.borrower_id) == (1, 1)
    mock_db.commit.assert_called_once()
    mock_counter.add.assert_called_once()


def test_borrow_book_not_found_raises_not_found(mock_db):
    stub_lookups(mock_db, book=None, borrower=make_borrower())

    with pytest.raises(BookNotFoundError):
        borrow_book(mock_db, book_id=99, borrower_id=1)

    mock_db.add.assert_not_called()


def test_borrow_book_borrower_not_found_raises_not_found(mock_db):
    stub_lookups(mock_db, book=make_book(), borrower=None)

    with pytest.raises(BorrowerNotFoundError):
        borrow_book(mock_db, book_id=1, borrower_id=99)

    mock_db.add.assert_not_called()


def test_borrow_book_borrower_already_holds_copy_raises_conflict(mock_db):
    stub_lookups(mock_db, book=make_book(), borrower=make_borrower())
    mock_db.flush.side_effect = IntegrityError("INSERT INTO loans", {}, Exception("UNIQUE"))

    with pytest.raises(AlreadyBorrowedByBorrowerError):
        borrow_book(mock_db, book_id=1, borrower_id=1)

    mock_db.rollback.assert_called_once()
    mock_db.execute.assert_not_called()  # no copy was taken
    mock_db.commit.assert_not_called()


@pytest.mark.parametrize(
    "lookups, expected",
    [
        ([make_book(), make_borrower(), None], BookNotFoundError),
        ([make_book(), make_borrower(), make_book(), None], BorrowerNotFoundError),
    ],
)
def test_borrow_book_deleted_while_borrowing_raises_not_found(mock_db, lookups, expected):
    # The loan insert fails on the foreign key because the book or borrower was just deleted.
    mock_db.query.return_value.filter.return_value.first.side_effect = lookups
    mock_db.flush.side_effect = IntegrityError("INSERT INTO loans", {}, Exception("FOREIGN KEY"))

    with pytest.raises(expected):
        borrow_book(mock_db, book_id=1, borrower_id=1)

    mock_db.commit.assert_not_called()


def test_borrow_book_no_copies_left_raises_conflict_and_rolls_back(mock_db):
    stub_lookups(mock_db, book=make_book(available_copies=0), borrower=make_borrower())
    stub_update_rowcount(mock_db, 0)

    with patch("app.services.loan_service.books_borrowed_counter") as mock_counter:
        with pytest.raises(NoCopiesAvailableError):
            borrow_book(mock_db, book_id=1, borrower_id=1)

    mock_db.rollback.assert_called_once()  # the loan insert is undone
    mock_db.commit.assert_not_called()
    mock_counter.add.assert_not_called()


# ---------------------------------------------------------------------------
# return_book
# ---------------------------------------------------------------------------


def test_return_book_success_closes_loan_and_restores_copy(mock_db):
    book = make_book(available_copies=0)
    stub_lookups(mock_db, book=book, borrower=make_borrower())
    stub_update_rowcount(mock_db, 1)

    result = return_book(mock_db, book_id=1, borrower_id=1)

    assert result is book
    assert mock_db.execute.call_count == 2  # close the loan, then increment the copies
    mock_db.commit.assert_called_once()


def test_return_book_without_active_loan_raises_not_found(mock_db):
    stub_lookups(mock_db, book=make_book(), borrower=make_borrower())
    stub_update_rowcount(mock_db, 0)

    with pytest.raises(LoanNotFoundError):
        return_book(mock_db, book_id=1, borrower_id=1)

    assert mock_db.execute.call_count == 1  # copies were not incremented
    mock_db.commit.assert_not_called()


def test_return_book_book_not_found_raises_not_found(mock_db):
    stub_lookups(mock_db, book=None, borrower=make_borrower())

    with pytest.raises(BookNotFoundError):
        return_book(mock_db, book_id=99, borrower_id=1)


def test_return_book_borrower_not_found_raises_not_found(mock_db):
    stub_lookups(mock_db, book=make_book(), borrower=None)

    with pytest.raises(BorrowerNotFoundError):
        return_book(mock_db, book_id=1, borrower_id=99)


# ---------------------------------------------------------------------------
# get_borrowed_books
# ---------------------------------------------------------------------------


def _stub_active_loan_books(mock_db, borrower, books):
    """Stub the borrower lookup and the join query over active loans."""
    mock_db.query.return_value.filter.return_value.first.return_value = borrower
    mock_db.query.return_value.join.return_value.filter.return_value.all.return_value = books


def test_get_borrowed_books_returns_books_from_active_loans(mock_db):
    books = [make_book(id=1, available_copies=0), make_book(id=2, isbn="000", available_copies=0)]
    _stub_active_loan_books(mock_db, make_borrower(), books)

    result = get_borrowed_books(mock_db, borrower_id=1)

    assert result == books


def test_get_borrowed_books_empty(mock_db):
    _stub_active_loan_books(mock_db, make_borrower(), [])

    result = get_borrowed_books(mock_db, borrower_id=1)

    assert result == []


def test_get_borrowed_books_borrower_not_found_raises_not_found(mock_db):
    mock_db.query.return_value.filter.return_value.first.return_value = None

    with pytest.raises(BorrowerNotFoundError):
        get_borrowed_books(mock_db, borrower_id=99)


# ---------------------------------------------------------------------------
# list_borrower_loans
# ---------------------------------------------------------------------------


def test_list_borrower_loans_returns_the_requested_page_newest_first(mock_db):
    loans = [Loan(id=2, book_id=1, borrower_id=1), Loan(id=1, book_id=1, borrower_id=1)]
    mock_db.query.return_value.filter.return_value.first.return_value = make_borrower()
    ordered = mock_db.query.return_value.filter.return_value.order_by.return_value
    ordered.limit.return_value.offset.return_value.all.return_value = loans

    result = list_borrower_loans(mock_db, borrower_id=1, limit=10, offset=20)

    assert result == loans
    ordered.limit.assert_called_once_with(10)
    ordered.limit.return_value.offset.assert_called_once_with(20)


def test_list_borrower_loans_borrower_not_found_raises_not_found(mock_db):
    mock_db.query.return_value.filter.return_value.first.return_value = None

    with pytest.raises(BorrowerNotFoundError):
        list_borrower_loans(mock_db, borrower_id=99, limit=50, offset=0)
