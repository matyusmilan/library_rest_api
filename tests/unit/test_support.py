"""Tests of the test infrastructure itself (tests/support).

The API clients are the one place that knows the URLs, so a typo there would show up as a
confusing failure in many tests. These tests pin down the request each client method sends.
"""

import json

import pytest
from httpx2 import Client, MockTransport, Response

from tests.support.builders import (
    book_payload,
    borrower_payload,
    isbn13,
    next_email,
    next_isbn,
)
from tests.support.clients import BookClient, BorrowerClient, HealthClient
from tests.support.problems import PROBLEM_JSON, assert_problem

# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------


def test_isbn13_matches_a_known_real_isbn():
    # Clean Code: 978-0-13-235088-4
    assert isbn13(13235088) == "9780132350884"


def test_generated_isbns_are_well_formed_and_unique():
    isbns = [next_isbn() for _ in range(1000)]

    assert len(set(isbns)) == 1000
    assert all(len(isbn) == 13 and isbn.isdigit() and isbn.startswith("978") for isbn in isbns)


def test_generated_emails_are_unique():
    emails = [next_email() for _ in range(1000)]

    assert len(set(emails)) == 1000


def test_book_payload_has_no_copy_count_so_the_api_default_applies():
    assert "total_copies" not in book_payload()


def test_payload_overrides_win_and_unrelated_fields_stay():
    payload = book_payload(title="Other", total_copies=3)

    assert (payload["title"], payload["total_copies"]) == ("Other", 3)
    assert payload["author"] == "Robert C. Martin"
    assert borrower_payload(name="Bob")["name"] == "Bob"


def test_every_payload_gets_a_fresh_isbn_and_email():
    assert book_payload()["isbn"] != book_payload()["isbn"]
    assert borrower_payload()["email"] != borrower_payload()["email"]


# ---------------------------------------------------------------------------
# API clients: the request each method sends
# ---------------------------------------------------------------------------


def _sent_by(call):
    """Run `call(http_client)` against a recording transport and return the one request."""
    seen = []

    def record(request):
        seen.append(request)
        return Response(200, json={})

    call(Client(base_url="http://test", transport=MockTransport(record)))
    [request] = seen
    return request


def books(http):
    return BookClient(http)


def borrowers(http):
    return BorrowerClient(http)


def health(http):
    return HealthClient(http)


# Each row: the call, the request line it must produce, and the JSON body it must send.
# Collection URLs end with a slash: without it the server answers with a 307 redirect.
REQUESTS = [
    (lambda h: books(h).create_book({"a": 1}), "POST /books/", {"a": 1}),
    (lambda h: books(h).get_book(7), "GET /books/7", None),
    (lambda h: books(h).list_books(limit=2, offset=4), "GET /books/?limit=2&offset=4", None),
    (lambda h: books(h).list_available_books(limit=1), "GET /books/available?limit=1", None),
    (lambda h: books(h).update_book(7, {"title": "x"}), "PATCH /books/7", {"title": "x"}),
    (lambda h: books(h).delete_book(7), "DELETE /books/7", None),
    (lambda h: books(h).borrow_book(7, 3), "POST /books/7/borrow", {"borrower_id": 3}),
    (lambda h: books(h).return_book(7, 3), "POST /books/7/return", {"borrower_id": 3}),
    (lambda h: borrowers(h).create_borrower({"a": 1}), "POST /borrowers/", {"a": 1}),
    (lambda h: borrowers(h).get_borrower(5), "GET /borrowers/5", None),
    (lambda h: borrowers(h).list_borrowers(limit=3), "GET /borrowers/?limit=3", None),
    (lambda h: borrowers(h).update_borrower(5, {"name": "x"}), "PATCH /borrowers/5", {"name": "x"}),
    (lambda h: borrowers(h).delete_borrower(5), "DELETE /borrowers/5", None),
    (lambda h: borrowers(h).list_borrowed_books(5), "GET /borrowers/5/books", None),
    (lambda h: borrowers(h).list_loans(5, limit=2), "GET /borrowers/5/loans?limit=2", None),
    (lambda h: health(h).check_liveness(), "GET /health/live", None),
    (lambda h: health(h).check_readiness(), "GET /health/ready", None),
]


@pytest.mark.parametrize("call, request_line, body", REQUESTS)
def test_client_method_sends_the_documented_request(call, request_line, body):
    request = _sent_by(call)

    assert f"{request.method} {request.url.raw_path.decode()}" == request_line
    assert (json.loads(request.content) if request.content else None) == body


def test_the_wrapped_http_client_stays_reachable_for_wire_level_tests():
    http = Client(base_url="http://test")

    assert BookClient(http).http is http
    assert BorrowerClient(http).http is http


# ---------------------------------------------------------------------------
# assert_problem
# ---------------------------------------------------------------------------


def _problem(status=404, content_type=PROBLEM_JSON, type_="urn:library:problem:book-not-found"):
    return Response(
        status, json={"status": status, "type": type_}, headers={"content-type": content_type}
    )


def test_assert_problem_returns_the_body_when_everything_matches():
    body = assert_problem(_problem(), 404, "book-not-found")

    assert body["type"] == "urn:library:problem:book-not-found"


def test_assert_problem_accepts_a_missing_type_check():
    assert assert_problem(_problem(), 404)["status"] == 404


@pytest.mark.parametrize(
    "response, status, problem_type",
    [
        (_problem(status=409), 404, None),  # wrong status
        (_problem(content_type="application/json"), 404, None),  # wrong content type
        (_problem(), 404, "borrower-not-found"),  # wrong type
    ],
)
def test_assert_problem_fails_on_a_mismatch(response, status, problem_type):
    with pytest.raises(AssertionError):
        assert_problem(response, status, problem_type)
