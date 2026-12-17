"""
Every error response is an RFC 9457 problem document (`application/problem+json`).

Members: `type` (a stable identifier clients can switch on), `title` (same for every
occurrence of a type), `status`, `detail` (this occurrence), `instance` (the request path).
Validation failures add `errors`.
"""

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.database import get_db
from app.error_handlers import register_error_handlers
from tests.support.builders import book_payload, borrower_payload
from tests.support.problems import PROBLEM_JSON, TYPE_PREFIX, assert_problem

# ---------------------------------------------------------------------------
# Domain errors (404 and 409)
# ---------------------------------------------------------------------------


def test_not_found_is_a_problem_document(book_client):
    response = book_client.get_book(9999)

    body = assert_problem(response, 404, "book-not-found")
    assert body == {
        "type": TYPE_PREFIX + "book-not-found",
        "title": "Book not found",
        "status": 404,
        "detail": "Book with id 9999 not found.",
        "instance": "/books/9999",
    }


def test_conflict_is_a_problem_document(book_client, make_book):
    book = make_book()

    response = book_client.create_book(book_payload(isbn=book["isbn"]))

    body = assert_problem(response, 409, "duplicate-isbn")
    assert body["title"] == "Duplicate ISBN"
    assert book["isbn"] in body["detail"]
    assert body["instance"] == "/books/"


def test_conflicts_of_one_status_have_distinct_types(book_client, make_book, make_borrower, lend):
    book = make_book(total_copies=1)
    first, second = make_borrower(), make_borrower()
    lend(book, first)

    # nothing left to lend
    no_copies = assert_problem(
        book_client.borrow_book(book["id"], second["id"]), 409, "no-copies-available"
    )
    # first already has a copy
    assert_problem(
        book_client.borrow_book(book["id"], first["id"]), 409, "already-borrowed-by-borrower"
    )

    assert no_copies["title"] == "No copies available"


# ---------------------------------------------------------------------------
# Details: every domain error names the records it is about
# ---------------------------------------------------------------------------


def test_borrower_not_found_detail_names_the_borrower(borrower_client):
    body = assert_problem(borrower_client.get_borrower(9999), 404, "borrower-not-found")

    assert body["detail"] == "Borrower with id 9999 not found."


def test_loan_not_found_detail_names_the_book_and_the_borrower(
    book_client, make_book, make_borrower
):
    book, borrower = make_book(), make_borrower()

    response = book_client.return_book(book["id"], borrower["id"])

    body = assert_problem(response, 404, "loan-not-found")
    assert body["detail"] == f"Borrower {borrower['id']} has no active loan for book {book['id']}."


def test_duplicate_email_detail_names_the_email(borrower_client, make_borrower):
    borrower = make_borrower()

    response = borrower_client.create_borrower(borrower_payload(email=borrower["email"]))

    body = assert_problem(response, 409, "duplicate-email")
    assert body["detail"] == f"A borrower with email '{borrower['email']}' already exists."


def test_no_copies_detail_names_the_book(book_client, make_book, make_borrower, lend):
    book = make_book()
    lend(book, make_borrower())

    response = book_client.borrow_book(book["id"], make_borrower()["id"])

    body = assert_problem(response, 409, "no-copies-available")
    assert body["detail"] == f"No copies of book with id {book['id']} are available."


def test_already_borrowed_detail_names_the_book_and_the_borrower(
    book_client, make_book, make_borrower, lend
):
    book, borrower = make_book(total_copies=2), make_borrower()
    lend(book, borrower)

    response = book_client.borrow_book(book["id"], borrower["id"])

    body = assert_problem(response, 409, "already-borrowed-by-borrower")
    assert body["detail"] == f"Borrower {borrower['id']} already has a copy of book {book['id']}."


def test_total_copies_below_loans_detail_names_the_book_and_the_loan_count(
    book_client, make_book, make_borrower, lend
):
    book = make_book(total_copies=3)
    lend(book, make_borrower())
    lend(book, make_borrower())

    response = book_client.update_book(book["id"], {"total_copies": 1})

    body = assert_problem(response, 409, "total-copies-below-loans")
    expected = f"Book {book['id']} has 2 copies on loan, so total_copies cannot be lower."
    assert body["detail"] == expected


def test_delete_book_on_loan_detail_names_the_book(book_client, make_book, make_borrower, lend):
    book = make_book()
    lend(book, make_borrower())

    body = assert_problem(book_client.delete_book(book["id"]), 409, "book-has-active-loans")

    assert body["detail"] == f"Book {book['id']} cannot be deleted while copies are on loan."


def test_delete_borrower_holding_a_book_detail_names_the_borrower(
    borrower_client, make_book, make_borrower, lend
):
    borrower = make_borrower()
    lend(make_book(), borrower)

    response = borrower_client.delete_borrower(borrower["id"])

    body = assert_problem(response, 409, "borrower-has-active-loans")
    assert body["detail"] == (
        f"Borrower {borrower['id']} cannot be deleted while holding borrowed books."
    )


# ---------------------------------------------------------------------------
# Validation errors (422)
# ---------------------------------------------------------------------------


def test_validation_error_is_a_problem_document_with_errors(book_client):
    response = book_client.create_book({})

    body = assert_problem(response, 422, "validation-error")
    assert isinstance(body["detail"], str)  # RFC 9457: a string, not the old list
    assert body["instance"] == "/books/"
    missing = {tuple(error["loc"]) for error in body["errors"]}
    assert {("body", "title"), ("body", "author"), ("body", "isbn")} <= missing


def test_validation_errors_carry_only_location_message_and_type(book_client):
    long_title = "A" * 300  # over the limit, so it is rejected

    response = book_client.create_book(book_payload(title=long_title))

    body = assert_problem(response, 422)
    assert all(set(error) == {"loc", "msg", "type"} for error in body["errors"])
    assert long_title not in response.text  # the rejected input is not echoed back


def test_malformed_json_is_a_problem_document(book_client):
    # Wire-level: the client methods only send valid JSON, so use the raw client.
    response = book_client.http.post(
        "/books/", content='{"title": ', headers={"Content-Type": "application/json"}
    )

    assert_problem(response, 422, "validation-error")


def test_invalid_query_parameter_is_a_problem_document(book_client):
    response = book_client.list_books(limit=0)

    body = assert_problem(response, 422)
    assert body["errors"][0]["loc"] == ["query", "limit"]


# ---------------------------------------------------------------------------
# Framework errors (unknown route, wrong method)
# ---------------------------------------------------------------------------


def test_unknown_route_is_a_problem_document(client):
    response = client.get("/nope")

    body = assert_problem(response, 404)
    assert body == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "Not Found",
        "instance": "/nope",
    }


def test_method_not_allowed_keeps_the_allow_header(client):
    response = client.delete("/borrowers/")

    body = assert_problem(response, 405)
    assert body["title"] == "Method Not Allowed"
    assert "GET" in response.headers["allow"]


@pytest.mark.parametrize("method", ["PATCH", "DELETE"])
def test_writing_to_the_available_list_is_405_not_a_book_id_error(client, method):
    response = client.request(method, "/books/available", json={"title": "x"})
    body = assert_problem(response, 405)
    assert body["instance"] == "/books/available"
    assert response.headers["allow"] == "GET"


# ---------------------------------------------------------------------------
# Unexpected errors (500)
# ---------------------------------------------------------------------------


def test_unexpected_error_is_a_generic_problem_document(client):
    def broken_session():
        raise RuntimeError("secret internal detail")
        yield  # pragma: no cover - makes this a generator, as FastAPI expects

    client.app.dependency_overrides[get_db] = broken_session
    # The default client re-raises server errors into the test; this one returns the response.
    response = TestClient(client.app, raise_server_exceptions=False).get("/books/")

    body = assert_problem(response, 500)
    assert body["detail"] == "An unexpected error occurred."
    assert "secret internal detail" not in response.text


# ---------------------------------------------------------------------------
# Consistency and documentation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "method, url, kwargs, expected",
    [
        ("get", "/books/9999", {}, 404),
        ("get", "/borrowers/9999", {}, 404),
        ("post", "/books/", {"json": {}}, 422),
        ("get", "/nope", {}, 404),
    ],
)
def test_status_member_matches_the_http_status(client, method, url, kwargs, expected):
    response = getattr(client, method)(url, **kwargs)

    assert response.status_code == expected
    assert response.json()["status"] == expected


def test_openapi_documents_the_validation_problem_not_the_old_default(client):
    schema = client.get("/openapi.json").json()

    content = schema["paths"]["/books/"]["post"]["responses"]["422"]["content"]

    assert list(content) == [PROBLEM_JSON]


def test_non_standard_status_code_still_gets_a_problem_document():
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/teapot")
    def teapot():
        raise HTTPException(status_code=499, detail="Client closed request")

    response = TestClient(app).get("/teapot")

    assert response.status_code == 499
    assert response.json()["title"] == "Error"  # no standard reason phrase exists for 499
    assert response.json()["detail"] == "Client closed request"
