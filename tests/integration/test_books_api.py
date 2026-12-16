"""
Integration tests for the /books endpoints.

These tests exercise the full HTTP stack (routing → service → SQLAlchemy → SQLite)
using a real in-memory database, so they verify that all layers work together
correctly end-to-end.
"""

from tests.support.builders import book_payload

# ---------------------------------------------------------------------------
# GET /books/
# ---------------------------------------------------------------------------


def test_list_books_empty(book_client):
    response = book_client.list_books()

    assert response.status_code == 200
    assert response.json() == []


def test_list_books_returns_added_books(book_client, make_book):
    make_book()
    make_book(title="The Pragmatic Programmer", author="David Thomas")

    response = book_client.list_books()

    assert response.status_code == 200
    assert len(response.json()) == 2


# ---------------------------------------------------------------------------
# GET /books/{id}
# ---------------------------------------------------------------------------


def test_get_book_returns_the_book(book_client, make_book):
    book = make_book()

    response = book_client.get_book(book["id"])

    assert response.status_code == 200
    assert response.json() == book


def test_get_book_not_found_returns_404(book_client):
    assert book_client.get_book(9999).status_code == 404


# ---------------------------------------------------------------------------
# POST /books/
# ---------------------------------------------------------------------------


def test_create_book_returns_201_with_book(book_client):
    payload = book_payload()

    response = book_client.create_book(payload)

    assert response.status_code == 201
    body = response.json()
    assert body["title"] == payload["title"]
    assert body["isbn"] == payload["isbn"]


def test_book_response_exposes_copy_counts_not_a_borrowed_flag(book_client):
    body = book_client.create_book(book_payload()).json()

    assert set(body) == {"id", "title", "author", "isbn", "total_copies", "available_copies"}


def test_create_book_defaults_to_single_available_copy(book_client):
    body = book_client.create_book(book_payload()).json()

    assert body["total_copies"] == 1
    assert body["available_copies"] == 1


def test_create_book_with_multiple_copies_makes_all_available(book_client):
    body = book_client.create_book(book_payload(total_copies=5)).json()

    assert body["total_copies"] == 5
    assert body["available_copies"] == 5


def test_create_book_sets_location_header_to_the_new_book(book_client):
    response = book_client.create_book(book_payload())

    location = response.headers["Location"]
    assert location == f"/books/{response.json()['id']}"
    assert book_client.http.get(location).json() == response.json()


def test_create_book_duplicate_isbn_returns_409(book_client, make_book):
    book = make_book()

    response = book_client.create_book(book_payload(isbn=book["isbn"]))

    assert response.status_code == 409


def test_create_book_missing_field_returns_422(book_client):
    response = book_client.create_book({"title": "Incomplete"})

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# POST /books/{book_id}/borrow
# ---------------------------------------------------------------------------


def test_borrow_book_success(book_client, make_book, make_borrower):
    book = make_book()
    borrower = make_borrower()

    response = book_client.borrow_book(book["id"], borrower["id"])

    assert response.status_code == 200
    body = response.json()
    assert body["total_copies"] == 1
    assert body["available_copies"] == 0


def test_borrow_book_not_found_returns_404(book_client, make_borrower):
    borrower = make_borrower()

    response = book_client.borrow_book(9999, borrower["id"])

    assert response.status_code == 404


def test_borrow_book_twice_by_same_borrower_returns_409(
    book_client, make_book, make_borrower, lend
):
    book = make_book()
    borrower = make_borrower()
    lend(book, borrower)

    response = book_client.borrow_book(book["id"], borrower["id"])

    assert response.status_code == 409


def test_borrow_book_borrower_not_found_returns_404(book_client, make_book):
    book = make_book()

    response = book_client.borrow_book(book["id"], 9999)

    assert response.status_code == 404
