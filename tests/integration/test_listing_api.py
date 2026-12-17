"""
Integration tests for the list endpoints and their shared `limit` / `offset` pagination.

  * /books/           every book in the library, borrowed out or not
  * /books/available  only books with at least one copy left to borrow
  * /borrowers/       every registered borrower
  * /borrowers/{id}/loans  a borrower's loan history, active and returned, newest first
"""

from datetime import UTC, datetime, timedelta

import pytest


@pytest.fixture
def client(backend_client):
    """Run the listing and paging tests on SQLite and on PostgreSQL."""
    return backend_client


# The two book lists, named by the BookClient method that calls them.
BOOK_LISTS = [
    pytest.param("list_books", id="/books/"),
    pytest.param("list_available_books", id="/books/available"),
]

INVALID_PAGING = [
    pytest.param({"limit": 0}, id="limit=0"),
    pytest.param({"limit": 101}, id="limit=101"),
    pytest.param({"limit": "abc"}, id="limit=abc"),
    pytest.param({"offset": -1}, id="offset=-1"),
    pytest.param({"offset": "x"}, id="offset=x"),
]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _ids(response) -> list[int]:
    assert response.status_code == 200
    return [item["id"] for item in response.json()]


def _loans(borrower_client, borrower_id: int, **params) -> list[dict]:
    response = borrower_client.list_loans(borrower_id, **params)
    assert response.status_code == 200
    return response.json()


# ---------------------------------------------------------------------------
# /books/ and /books/available
# ---------------------------------------------------------------------------


def test_books_lists_every_book_including_fully_borrowed_ones(
    book_client, make_book, make_borrower, lend
):
    borrowed_out, in_stock = make_book(), make_book()
    lend(borrowed_out, make_borrower())

    assert _ids(book_client.list_books()) == [borrowed_out["id"], in_stock["id"]]


def test_available_excludes_books_with_no_copy_left(book_client, make_book, make_borrower, lend):
    borrowed_out, in_stock = make_book(), make_book()
    lend(borrowed_out, make_borrower())

    assert _ids(book_client.list_available_books()) == [in_stock["id"]]


def test_available_includes_a_book_with_some_copies_still_free(
    book_client, make_book, make_borrower, lend
):
    book = make_book(total_copies=2)
    lend(book, make_borrower())

    assert _ids(book_client.list_available_books()) == [book["id"]]


def test_returned_book_is_available_again(book_client, make_book, make_borrower, lend, give_back):
    book = make_book()
    borrower = make_borrower()
    lend(book, borrower)
    assert _ids(book_client.list_available_books()) == []

    give_back(book, borrower)

    assert _ids(book_client.list_available_books()) == [book["id"]]


def test_available_is_empty_on_a_fresh_library(book_client):
    assert book_client.list_available_books().json() == []


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("list_method", BOOK_LISTS)
def test_limit_and_offset_select_a_page_in_id_order(book_client, make_book, list_method):
    created = [make_book()["id"] for _ in range(5)]
    list_books = getattr(book_client, list_method)

    assert _ids(list_books(limit=2)) == created[:2]
    assert _ids(list_books(limit=2, offset=2)) == created[2:4]
    assert _ids(list_books(limit=2, offset=4)) == created[4:]


def test_updated_rows_keep_their_place_in_id_order(book_client, make_book, make_borrower, lend):
    """PostgreSQL moves an updated row physically, so only ORDER BY keeps the order stable."""
    created = [make_book(total_copies=2) for _ in range(4)]
    for book in created[:2]:
        lend(book, make_borrower())
    assert _ids(book_client.list_books()) == [book["id"] for book in created]


def test_a_book_added_between_two_pages_causes_no_duplicate_and_no_gap(book_client, make_book):
    created = [make_book()["id"] for _ in range(4)]
    first_page = _ids(book_client.list_books(limit=2))
    created.append(make_book()["id"])  # a new row sorts last, so it cannot shift earlier pages
    second_page = _ids(book_client.list_books(limit=2, offset=2))
    third_page = _ids(book_client.list_books(limit=2, offset=4))
    assert first_page + second_page + third_page == created


@pytest.mark.parametrize("list_method", BOOK_LISTS)
def test_offset_past_the_end_returns_an_empty_page(book_client, make_book, list_method):
    make_book()

    assert _ids(getattr(book_client, list_method)(offset=10)) == []


def test_default_page_size_is_50(book_client, make_book):
    for _ in range(51):
        make_book()

    assert len(_ids(book_client.list_books())) == 50


def test_limit_of_100_is_accepted(book_client):
    assert book_client.list_books(limit=100).status_code == 200


@pytest.mark.parametrize("params", INVALID_PAGING)
@pytest.mark.parametrize("list_method", BOOK_LISTS)
def test_invalid_pagination_returns_422(book_client, list_method, params):
    assert getattr(book_client, list_method)(**params).status_code == 422


# ---------------------------------------------------------------------------
# GET /borrowers/
# ---------------------------------------------------------------------------


def test_borrowers_list_is_empty_on_a_fresh_library(borrower_client):
    assert borrower_client.list_borrowers().json() == []


def test_borrowers_list_returns_everyone_in_id_order(borrower_client, make_borrower):
    created = [make_borrower()["id"] for _ in range(3)]

    assert _ids(borrower_client.list_borrowers()) == created


def test_borrowers_limit_and_offset_select_a_page(borrower_client, make_borrower):
    created = [make_borrower()["id"] for _ in range(5)]

    assert _ids(borrower_client.list_borrowers(limit=2, offset=2)) == created[2:4]


def test_borrowers_default_page_size_is_50(borrower_client, make_borrower):
    for _ in range(51):
        make_borrower()

    assert len(_ids(borrower_client.list_borrowers())) == 50


@pytest.mark.parametrize("params", INVALID_PAGING)
def test_borrowers_invalid_pagination_returns_422(borrower_client, params):
    assert borrower_client.list_borrowers(**params).status_code == 422


# ---------------------------------------------------------------------------
# GET /borrowers/{id}/loans  (loan history)
# ---------------------------------------------------------------------------


def test_loan_history_is_empty_for_a_borrower_who_never_borrowed(borrower_client, make_borrower):
    borrower = make_borrower()

    assert _loans(borrower_client, borrower["id"]) == []


def test_loan_history_of_an_unknown_borrower_returns_404(borrower_client):
    assert borrower_client.list_loans(9999).status_code == 404


def test_active_loan_has_no_return_time(borrower_client, make_book, make_borrower, lend):
    book, borrower = make_book(), make_borrower()
    lend(book, borrower)

    [loan] = _loans(borrower_client, borrower["id"])

    assert set(loan) == {"id", "book_id", "borrower_id", "borrowed_at", "returned_at"}
    assert (loan["book_id"], loan["borrower_id"]) == (book["id"], borrower["id"])
    assert loan["borrowed_at"] is not None
    assert loan["returned_at"] is None


def test_returned_loan_stays_in_the_history_with_its_return_time(
    borrower_client, make_book, make_borrower, lend, give_back
):
    book, borrower = make_book(), make_borrower()
    lend(book, borrower)
    give_back(book, borrower)

    [loan] = _loans(borrower_client, borrower["id"])

    assert loan["returned_at"] is not None
    assert borrower_client.list_borrowed_books(borrower["id"]).json() == []  # no longer "borrowed"


def test_loan_history_is_newest_first_and_keeps_repeat_loans_of_one_book(
    borrower_client, make_book, make_borrower, lend, give_back
):
    first, second = make_book(), make_book()
    borrower = make_borrower()
    lend(first, borrower)
    give_back(first, borrower)
    lend(second, borrower)
    lend(first, borrower)  # the same title again, after returning it

    loans = _loans(borrower_client, borrower["id"])

    assert [loan["book_id"] for loan in loans] == [first["id"], second["id"], first["id"]]
    assert [loan["returned_at"] is None for loan in loans] == [True, True, False]
    assert [loan["id"] for loan in loans] == sorted((loan["id"] for loan in loans), reverse=True)


def test_loan_history_lists_only_that_borrowers_loans(
    borrower_client, make_book, make_borrower, lend
):
    book = make_book(total_copies=2)
    mine, other = make_borrower(), make_borrower()
    lend(book, mine)
    lend(book, other)

    loans = _loans(borrower_client, mine["id"])

    assert [loan["borrower_id"] for loan in loans] == [mine["id"]]


def test_loan_timestamps_are_utc_and_ordered(
    borrower_client, make_book, make_borrower, lend, give_back
):
    book, borrower = make_book(), make_borrower()
    lend(book, borrower)
    give_back(book, borrower)

    [loan] = _loans(borrower_client, borrower["id"])
    borrowed_at = datetime.fromisoformat(loan["borrowed_at"])
    returned_at = datetime.fromisoformat(loan["returned_at"])

    assert borrowed_at.utcoffset() == timedelta(0), "timestamps must carry a UTC offset"
    assert returned_at.utcoffset() == timedelta(0)
    assert borrowed_at <= returned_at <= datetime.now(UTC)


def test_deleting_a_book_removes_its_loans_from_the_history(
    book_client, borrower_client, make_book, make_borrower, lend, give_back
):
    book, kept = make_book(), make_book()
    borrower = make_borrower()
    for item in (book, kept):
        lend(item, borrower)
        give_back(item, borrower)

    assert book_client.delete_book(book["id"]).status_code == 204

    assert [loan["book_id"] for loan in _loans(borrower_client, borrower["id"])] == [kept["id"]]


def test_loan_history_limit_and_offset_page_through_newest_first(
    borrower_client, make_book, make_borrower, lend, give_back
):
    borrower = make_borrower()
    book = make_book()
    for _ in range(5):
        lend(book, borrower)
        give_back(book, borrower)
    newest_first = [loan["id"] for loan in _loans(borrower_client, borrower["id"])]

    first_page = _loans(borrower_client, borrower["id"], limit=2)
    assert [loan["id"] for loan in first_page] == newest_first[:2]
    page = _loans(borrower_client, borrower["id"], limit=2, offset=2)
    assert [loan["id"] for loan in page] == newest_first[2:4]
    assert _loans(borrower_client, borrower["id"], offset=10) == []


def test_loan_history_default_page_size_is_50(
    borrower_client, make_book, make_borrower, lend, give_back
):
    borrower = make_borrower()
    book = make_book()
    for _ in range(51):
        lend(book, borrower)
        give_back(book, borrower)

    assert len(_loans(borrower_client, borrower["id"])) == 50


@pytest.mark.parametrize("params", INVALID_PAGING)
def test_loan_history_invalid_pagination_returns_422(borrower_client, make_borrower, params):
    borrower = make_borrower()

    assert borrower_client.list_loans(borrower["id"], **params).status_code == 422
