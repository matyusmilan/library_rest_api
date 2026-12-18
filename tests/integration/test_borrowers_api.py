"""
Integration tests for the /borrowers endpoints.

These tests exercise the full HTTP stack (routing → service → SQLAlchemy → SQLite)
using a real in-memory database, verifying all layers work together end-to-end.
"""

from tests.support.builders import borrower_payload

# ---------------------------------------------------------------------------
# POST /borrowers/
# ---------------------------------------------------------------------------


def test_create_borrower_returns_201_with_borrower(borrower_client):
    payload = borrower_payload()

    response = borrower_client.create_borrower(payload)

    assert response.status_code == 201
    body = response.json()
    assert body["name"] == payload["name"]
    assert body["email"] == payload["email"]
    assert "id" in body


def test_create_borrower_sets_location_header_to_the_new_borrower(borrower_client):
    response = borrower_client.create_borrower(borrower_payload())

    location = response.headers["Location"]
    assert location == f"/borrowers/{response.json()['id']}"
    assert borrower_client.http.get(location).json() == response.json()


def test_create_borrower_duplicate_email_returns_409(borrower_client, make_borrower):
    borrower = make_borrower()

    response = borrower_client.create_borrower(borrower_payload(email=borrower["email"]))

    assert response.status_code == 409


def test_create_borrower_duplicate_email_differing_only_in_domain_case_returns_409(
    borrower_client,
):
    borrower_client.create_borrower(borrower_payload(email="Pat@Case-Test.example.com"))

    response = borrower_client.create_borrower(borrower_payload(email="Pat@CASE-TEST.example.com"))

    assert response.status_code == 409


def test_create_borrower_stores_the_domain_in_lower_case(borrower_client):
    response = borrower_client.create_borrower(borrower_payload(email="Pat@Lower-Case.EXAMPLE.com"))

    assert response.status_code == 201
    assert response.json()["email"] == "Pat@lower-case.example.com"


def test_update_borrower_email_duplicate_differing_only_in_domain_case_returns_409(
    borrower_client, make_borrower
):
    make_borrower(email="Lee@Update-Case.example.com")
    other = make_borrower()

    response = borrower_client.update_borrower(
        other["id"], {"email": "Lee@UPDATE-CASE.example.com"}
    )

    assert response.status_code == 409


def test_create_borrower_invalid_email_returns_422(borrower_client):
    response = borrower_client.create_borrower({"name": "Bob", "email": "not-an-email"})

    assert response.status_code == 422


def test_create_borrower_missing_name_returns_422(borrower_client):
    response = borrower_client.create_borrower({"email": "bob@example.com"})

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# GET /borrowers/{borrower_id}
# ---------------------------------------------------------------------------


def test_get_borrower_success(borrower_client, make_borrower):
    borrower = make_borrower()

    response = borrower_client.get_borrower(borrower["id"])

    assert response.status_code == 200
    assert response.json()["id"] == borrower["id"]
    assert response.json()["email"] == borrower["email"]


def test_get_borrower_not_found_returns_404(borrower_client):
    response = borrower_client.get_borrower(9999)

    assert response.status_code == 404


# ---------------------------------------------------------------------------
# GET /borrowers/{borrower_id}/books
# ---------------------------------------------------------------------------


def test_get_borrowed_books_empty(borrower_client, make_borrower):
    borrower = make_borrower()

    response = borrower_client.list_borrowed_books(borrower["id"])

    assert response.status_code == 200
    assert response.json() == []


def test_get_borrowed_books_returns_borrowed_book(borrower_client, make_borrower, make_book, lend):
    borrower = make_borrower()
    book = make_book()
    lend(book, borrower)

    response = borrower_client.list_borrowed_books(borrower["id"])

    assert response.status_code == 200
    books = response.json()
    assert len(books) == 1
    assert books[0]["id"] == book["id"]
    assert books[0]["available_copies"] == 0


def test_get_borrowed_books_borrower_not_found_returns_404(borrower_client):
    response = borrower_client.list_borrowed_books(9999)

    assert response.status_code == 404
