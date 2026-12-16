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

PROBLEM_JSON = "application/problem+json"
TYPE_PREFIX = "urn:library:problem:"

BOOK = {"title": "Clean Code", "author": "Robert C. Martin", "isbn": "978-0-13-235088-4"}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _create_book(client: TestClient, copies: int = 1) -> dict:
    response = client.post("/books/", json={**BOOK, "total_copies": copies})
    assert response.status_code == 201
    return response.json()


def _create_borrower(client: TestClient, n: int = 1) -> dict:
    response = client.post("/borrowers/", json={"name": f"U{n}", "email": f"u{n}@example.com"})
    assert response.status_code == 201
    return response.json()


def _borrow(client: TestClient, book_id: int, borrower_id: int):
    return client.post(f"/books/{book_id}/borrow", json={"borrower_id": borrower_id})


# ---------------------------------------------------------------------------
# Domain errors (404 and 409)
# ---------------------------------------------------------------------------


def test_not_found_is_a_problem_document(client: TestClient):
    response = client.get("/books/9999")

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json() == {
        "type": TYPE_PREFIX + "book-not-found",
        "title": "Book not found",
        "status": 404,
        "detail": "Book with id 9999 not found.",
        "instance": "/books/9999",
    }


def test_conflict_is_a_problem_document(client: TestClient):
    _create_book(client)

    response = client.post("/books/", json=BOOK)

    assert response.status_code == 409
    assert response.headers["content-type"] == PROBLEM_JSON
    body = response.json()
    assert body["type"] == TYPE_PREFIX + "duplicate-isbn"
    assert body["title"] == "Duplicate ISBN"
    assert body["status"] == 409
    assert "978-0-13-235088-4" in body["detail"]
    assert body["instance"] == "/books/"


def test_conflicts_of_one_status_have_distinct_types(client: TestClient):
    book = _create_book(client, copies=1)
    first, second = _create_borrower(client, 1), _create_borrower(client, 2)
    _borrow(client, book["id"], first["id"])

    no_copies = _borrow(client, book["id"], second["id"]).json()  # nothing left to lend
    holds_one = _borrow(client, book["id"], first["id"]).json()  # first already has a copy

    assert no_copies["type"] == TYPE_PREFIX + "no-copies-available"
    assert holds_one["type"] == TYPE_PREFIX + "already-borrowed-by-borrower"
    assert no_copies["title"] == "No copies available"


# ---------------------------------------------------------------------------
# Validation errors (422)
# ---------------------------------------------------------------------------


def test_validation_error_is_a_problem_document_with_errors(client: TestClient):
    response = client.post("/books/", json={})

    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM_JSON
    body = response.json()
    assert body["type"] == TYPE_PREFIX + "validation-error"
    assert body["status"] == 422
    assert isinstance(body["detail"], str)  # RFC 9457: a string, not the old list
    assert body["instance"] == "/books/"
    missing = {tuple(error["loc"]) for error in body["errors"]}
    assert {("body", "title"), ("body", "author"), ("body", "isbn")} <= missing


def test_validation_errors_carry_only_location_message_and_type(client: TestClient):
    long_title = "A" * 300  # over the limit, so it is rejected

    response = client.post("/books/", json={**BOOK, "title": long_title})

    assert response.status_code == 422
    assert all(set(error) == {"loc", "msg", "type"} for error in response.json()["errors"])
    assert long_title not in response.text  # the rejected input is not echoed back


def test_malformed_json_is_a_problem_document(client: TestClient):
    response = client.post(
        "/books/", content='{"title": ', headers={"Content-Type": "application/json"}
    )

    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json()["type"] == TYPE_PREFIX + "validation-error"


def test_invalid_query_parameter_is_a_problem_document(client: TestClient):
    response = client.get("/books/?limit=0")

    assert response.status_code == 422
    assert response.json()["errors"][0]["loc"] == ["query", "limit"]


# ---------------------------------------------------------------------------
# Framework errors (unknown route, wrong method)
# ---------------------------------------------------------------------------


def test_unknown_route_is_a_problem_document(client: TestClient):
    response = client.get("/nope")

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "Not Found",
        "instance": "/nope",
    }


def test_method_not_allowed_keeps_the_allow_header(client: TestClient):
    response = client.delete("/borrowers/")

    assert response.status_code == 405
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json()["title"] == "Method Not Allowed"
    assert "GET" in response.headers["allow"]


# ---------------------------------------------------------------------------
# Unexpected errors (500)
# ---------------------------------------------------------------------------


def test_unexpected_error_is_a_generic_problem_document(client: TestClient):
    def broken_session():
        raise RuntimeError("secret internal detail")
        yield  # pragma: no cover - makes this a generator, as FastAPI expects

    client.app.dependency_overrides[get_db] = broken_session
    # The default client re-raises server errors into the test; this one returns the response.
    response = TestClient(client.app, raise_server_exceptions=False).get("/books/")

    assert response.status_code == 500
    assert response.headers["content-type"] == PROBLEM_JSON
    assert response.json()["detail"] == "An unexpected error occurred."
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
def test_status_member_matches_the_http_status(client: TestClient, method, url, kwargs, expected):
    response = getattr(client, method)(url, **kwargs)

    assert response.status_code == expected
    assert response.json()["status"] == expected


def test_openapi_documents_the_validation_problem_not_the_old_default(client: TestClient):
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
