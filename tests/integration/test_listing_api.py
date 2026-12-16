"""
Integration tests for the list endpoints and their shared `limit` / `offset` pagination.

  * /books/           every book in the library, borrowed out or not
  * /books/available  only books with at least one copy left to borrow
  * /borrowers/       every registered borrower
  * /borrowers/{id}/loans  a borrower's loan history, active and returned, newest first
"""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

BOOK_LISTS = ["/books/", "/books/available"]

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _isbn(n: int) -> str:
    return f"978000000{n:04d}"  # 13 digits, accepted by the ISBN validator


def _create_book(client: TestClient, n: int = 1, copies: int = 1) -> dict:
    payload = {"title": f"Book {n}", "author": "Author", "isbn": _isbn(n), "total_copies": copies}
    response = client.post("/books/", json=payload)
    assert response.status_code == 201
    return response.json()


def _create_borrower(client: TestClient, n: int = 1) -> dict:
    payload = {"name": f"User {n}", "email": f"user{n}@example.com"}
    response = client.post("/borrowers/", json=payload)
    assert response.status_code == 201
    return response.json()


def _borrow(client: TestClient, book_id: int, borrower_id: int) -> None:
    response = client.post(f"/books/{book_id}/borrow", json={"borrower_id": borrower_id})
    assert response.status_code == 200


def _return(client: TestClient, book_id: int, borrower_id: int) -> None:
    response = client.post(f"/books/{book_id}/return", json={"borrower_id": borrower_id})
    assert response.status_code == 200


def _loans(client: TestClient, borrower_id: int, query: str = "") -> list[dict]:
    response = client.get(f"/borrowers/{borrower_id}/loans{query}")
    assert response.status_code == 200
    return response.json()


def _ids(client: TestClient, url: str) -> list[int]:
    response = client.get(url)
    assert response.status_code == 200
    return [item["id"] for item in response.json()]


# ---------------------------------------------------------------------------
# /books/ and /books/available
# ---------------------------------------------------------------------------


def test_books_lists_every_book_including_fully_borrowed_ones(client: TestClient):
    borrowed_out = _create_book(client, 1)
    in_stock = _create_book(client, 2)
    borrower = _create_borrower(client)
    client.post(f"/books/{borrowed_out['id']}/borrow", json={"borrower_id": borrower["id"]})

    assert _ids(client, "/books/") == [borrowed_out["id"], in_stock["id"]]


def test_available_excludes_books_with_no_copy_left(client: TestClient):
    borrowed_out = _create_book(client, 1)
    in_stock = _create_book(client, 2)
    borrower = _create_borrower(client)
    client.post(f"/books/{borrowed_out['id']}/borrow", json={"borrower_id": borrower["id"]})

    assert _ids(client, "/books/available") == [in_stock["id"]]


def test_available_includes_a_book_with_some_copies_still_free(client: TestClient):
    book = _create_book(client, copies=2)
    borrower = _create_borrower(client)
    client.post(f"/books/{book['id']}/borrow", json={"borrower_id": borrower["id"]})

    assert _ids(client, "/books/available") == [book["id"]]


def test_returned_book_is_available_again(client: TestClient):
    book = _create_book(client)
    borrower = _create_borrower(client)
    client.post(f"/books/{book['id']}/borrow", json={"borrower_id": borrower["id"]})
    assert _ids(client, "/books/available") == []

    client.post(f"/books/{book['id']}/return", json={"borrower_id": borrower["id"]})

    assert _ids(client, "/books/available") == [book["id"]]


def test_available_is_empty_on_a_fresh_library(client: TestClient):
    assert client.get("/books/available").json() == []


# ---------------------------------------------------------------------------
# Pagination
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("url", BOOK_LISTS)
def test_limit_and_offset_select_a_page_in_id_order(client: TestClient, url: str):
    created = [_create_book(client, n)["id"] for n in range(1, 6)]

    assert _ids(client, f"{url}?limit=2") == created[:2]
    assert _ids(client, f"{url}?limit=2&offset=2") == created[2:4]
    assert _ids(client, f"{url}?limit=2&offset=4") == created[4:]


@pytest.mark.parametrize("url", BOOK_LISTS)
def test_offset_past_the_end_returns_an_empty_page(client: TestClient, url: str):
    _create_book(client)

    assert _ids(client, f"{url}?offset=10") == []


def test_default_page_size_is_50(client: TestClient):
    for n in range(1, 52):
        _create_book(client, n)

    assert len(_ids(client, "/books/")) == 50


def test_limit_of_100_is_accepted(client: TestClient):
    assert client.get("/books/?limit=100").status_code == 200


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "limit=abc", "offset=-1", "offset=x"])
@pytest.mark.parametrize("url", BOOK_LISTS)
def test_invalid_pagination_returns_422(client: TestClient, url: str, query: str):
    assert client.get(f"{url}?{query}").status_code == 422


# ---------------------------------------------------------------------------
# GET /borrowers/
# ---------------------------------------------------------------------------


def test_borrowers_list_is_empty_on_a_fresh_library(client: TestClient):
    assert client.get("/borrowers/").json() == []


def test_borrowers_list_returns_everyone_in_id_order(client: TestClient):
    created = [_create_borrower(client, n)["id"] for n in range(1, 4)]

    assert _ids(client, "/borrowers/") == created


def test_borrowers_limit_and_offset_select_a_page(client: TestClient):
    created = [_create_borrower(client, n)["id"] for n in range(1, 6)]

    assert _ids(client, "/borrowers/?limit=2&offset=2") == created[2:4]


def test_borrowers_default_page_size_is_50(client: TestClient):
    for n in range(1, 52):
        _create_borrower(client, n)

    assert len(_ids(client, "/borrowers/")) == 50


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "limit=abc", "offset=-1", "offset=x"])
def test_borrowers_invalid_pagination_returns_422(client: TestClient, query: str):
    assert client.get(f"/borrowers/?{query}").status_code == 422


# ---------------------------------------------------------------------------
# GET /borrowers/{id}/loans  (loan history)
# ---------------------------------------------------------------------------


def test_loan_history_is_empty_for_a_borrower_who_never_borrowed(client: TestClient):
    borrower = _create_borrower(client)

    assert _loans(client, borrower["id"]) == []


def test_loan_history_of_an_unknown_borrower_returns_404(client: TestClient):
    assert client.get("/borrowers/9999/loans").status_code == 404


def test_active_loan_has_no_return_time(client: TestClient):
    book, borrower = _create_book(client), _create_borrower(client)
    _borrow(client, book["id"], borrower["id"])

    [loan] = _loans(client, borrower["id"])

    assert set(loan) == {"id", "book_id", "borrower_id", "borrowed_at", "returned_at"}
    assert (loan["book_id"], loan["borrower_id"]) == (book["id"], borrower["id"])
    assert loan["borrowed_at"] is not None
    assert loan["returned_at"] is None


def test_returned_loan_stays_in_the_history_with_its_return_time(client: TestClient):
    book, borrower = _create_book(client), _create_borrower(client)
    _borrow(client, book["id"], borrower["id"])
    _return(client, book["id"], borrower["id"])

    [loan] = _loans(client, borrower["id"])

    assert loan["returned_at"] is not None
    assert client.get(f"/borrowers/{borrower['id']}/books").json() == []  # no longer "borrowed"


def test_loan_history_is_newest_first_and_keeps_repeat_loans_of_one_book(client: TestClient):
    first, second = _create_book(client, 1), _create_book(client, 2)
    borrower = _create_borrower(client)
    _borrow(client, first["id"], borrower["id"])
    _return(client, first["id"], borrower["id"])
    _borrow(client, second["id"], borrower["id"])
    _borrow(client, first["id"], borrower["id"])  # the same title again, after returning it

    loans = _loans(client, borrower["id"])

    assert [loan["book_id"] for loan in loans] == [first["id"], second["id"], first["id"]]
    assert [loan["returned_at"] is None for loan in loans] == [True, True, False]
    assert [loan["id"] for loan in loans] == sorted((loan["id"] for loan in loans), reverse=True)


def test_loan_history_lists_only_that_borrowers_loans(client: TestClient):
    book = _create_book(client, copies=2)
    mine, other = _create_borrower(client, 1), _create_borrower(client, 2)
    _borrow(client, book["id"], mine["id"])
    _borrow(client, book["id"], other["id"])

    loans = _loans(client, mine["id"])

    assert [loan["borrower_id"] for loan in loans] == [mine["id"]]


def test_loan_timestamps_are_utc_and_ordered(client: TestClient):
    book, borrower = _create_book(client), _create_borrower(client)
    _borrow(client, book["id"], borrower["id"])
    _return(client, book["id"], borrower["id"])

    [loan] = _loans(client, borrower["id"])
    borrowed_at = datetime.fromisoformat(loan["borrowed_at"])
    returned_at = datetime.fromisoformat(loan["returned_at"])

    assert borrowed_at.utcoffset() == timedelta(0), "timestamps must carry a UTC offset"
    assert returned_at.utcoffset() == timedelta(0)
    assert borrowed_at <= returned_at <= datetime.now(UTC)


def test_deleting_a_book_removes_its_loans_from_the_history(client: TestClient):
    book, kept = _create_book(client, 1), _create_book(client, 2)
    borrower = _create_borrower(client)
    for item in (book, kept):
        _borrow(client, item["id"], borrower["id"])
        _return(client, item["id"], borrower["id"])

    assert client.delete(f"/books/{book['id']}").status_code == 204

    assert [loan["book_id"] for loan in _loans(client, borrower["id"])] == [kept["id"]]


def test_loan_history_limit_and_offset_page_through_newest_first(client: TestClient):
    borrower = _create_borrower(client)
    book = _create_book(client)
    for _ in range(5):
        _borrow(client, book["id"], borrower["id"])
        _return(client, book["id"], borrower["id"])
    newest_first = [loan["id"] for loan in _loans(client, borrower["id"])]

    assert [loan["id"] for loan in _loans(client, borrower["id"], "?limit=2")] == newest_first[:2]
    page = _loans(client, borrower["id"], "?limit=2&offset=2")
    assert [loan["id"] for loan in page] == newest_first[2:4]
    assert _loans(client, borrower["id"], "?offset=10") == []


def test_loan_history_default_page_size_is_50(client: TestClient):
    borrower = _create_borrower(client)
    book = _create_book(client)
    for _ in range(51):
        _borrow(client, book["id"], borrower["id"])
        _return(client, book["id"], borrower["id"])

    assert len(_loans(client, borrower["id"])) == 50


@pytest.mark.parametrize("query", ["limit=0", "limit=101", "limit=abc", "offset=-1", "offset=x"])
def test_loan_history_invalid_pagination_returns_422(client: TestClient, query: str):
    borrower = _create_borrower(client)

    assert client.get(f"/borrowers/{borrower['id']}/loans?{query}").status_code == 422
