"""
Input boundary and validation tests.

These tests verify that the API correctly rejects invalid or out-of-range
input at the HTTP layer. Every test targets a specific schema constraint
(min_length, max_length, gt) to confirm the boundary is enforced — both
below and at the limit — rather than relying on typical happy-path values.

Most tests use the API clients and fixtures from conftest.py. The HTTP-level robustness
tests at the end use the raw client on purpose: they send requests the clients cannot,
such as malformed JSON or a missing Content-Type.
"""

import pytest

from tests.support.builders import book_payload, borrower_payload

# ---------------------------------------------------------------------------
# BookCreate – title boundaries
# ---------------------------------------------------------------------------


def test_book_title_empty_string_returns_422(book_client):
    assert book_client.create_book(book_payload(title="")).status_code == 422


def test_book_title_at_max_length_returns_201(book_client):
    assert book_client.create_book(book_payload(title="A" * 255)).status_code == 201


def test_book_title_exceeds_max_length_returns_422(book_client):
    assert book_client.create_book(book_payload(title="A" * 256)).status_code == 422


# ---------------------------------------------------------------------------
# BookCreate – author boundaries
# ---------------------------------------------------------------------------


def test_book_author_empty_string_returns_422(book_client):
    assert book_client.create_book(book_payload(author="")).status_code == 422


def test_book_author_at_max_length_returns_201(book_client):
    assert book_client.create_book(book_payload(author="B" * 255)).status_code == 201


def test_book_author_exceeds_max_length_returns_422(book_client):
    assert book_client.create_book(book_payload(author="B" * 256)).status_code == 422


# ---------------------------------------------------------------------------
# BookCreate – total_copies boundaries (1..1000)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("copies", [1, 5, 1000])
def test_book_total_copies_within_range_returns_201(book_client, copies: int):
    response = book_client.create_book(book_payload(total_copies=copies))

    assert response.status_code == 201
    assert response.json()["total_copies"] == copies


@pytest.mark.parametrize("copies", [0, -1, 1001, 2.5, "three", None])
def test_book_total_copies_out_of_range_or_invalid_returns_422(book_client, copies):
    assert book_client.create_book(book_payload(total_copies=copies)).status_code == 422


# ---------------------------------------------------------------------------
# BookCreate – isbn format validation
# ---------------------------------------------------------------------------


def test_book_isbn10_compact_valid(book_client):
    # compact ISBN-10 without hyphens
    assert book_client.create_book(book_payload(isbn="0306406152")).status_code == 201


def test_book_isbn10_hyphenated_valid(book_client):
    assert book_client.create_book(book_payload(isbn="0-306-40615-2")).status_code == 201


def test_book_isbn10_with_x_check_digit_valid(book_client):
    # X is a valid check digit for ISBN-10
    assert book_client.create_book(book_payload(isbn="0-306-40615-X")).status_code == 201


def test_book_isbn13_compact_valid(book_client):
    assert book_client.create_book(book_payload(isbn="9780306406157")).status_code == 201


def test_book_isbn13_hyphenated_valid(book_client):
    assert book_client.create_book(book_payload(isbn="978-0-306-40615-7")).status_code == 201


def test_book_isbn13_with_spaces_valid(book_client):
    # spaces are ignored, like hyphens
    assert book_client.create_book(book_payload(isbn="978 0 306 40615 7")).status_code == 201


def test_book_isbn13_979_prefix_valid(book_client):
    # ISBN-13 can start with 979 as well as 978
    assert book_client.create_book(book_payload(isbn="9790306406157")).status_code == 201


def test_book_isbn_random_string_returns_422(book_client):
    assert book_client.create_book(book_payload(isbn="notanisbn")).status_code == 422


def test_book_isbn_all_letters_returns_422(book_client):
    assert book_client.create_book(book_payload(isbn="ABCDEFGHIJ")).status_code == 422


def test_book_isbn_wrong_length_digits_returns_422(book_client):
    # 11 digits — not a valid ISBN-10 or ISBN-13 length
    assert book_client.create_book(book_payload(isbn="12345678901")).status_code == 422


def test_book_isbn13_wrong_prefix_returns_422(book_client):
    # ISBN-13 must start with 978 or 979; 977 is invalid
    assert book_client.create_book(book_payload(isbn="9770306406157")).status_code == 422


def test_book_isbn_special_characters_returns_422(book_client):
    assert book_client.create_book(book_payload(isbn="!@#$%^&*()")).status_code == 422


def test_invalid_isbn_message_explains_the_accepted_formats(book_client):
    response = book_client.create_book(book_payload(isbn="notanisbn"))

    assert response.json()["errors"][0]["msg"] == (
        "Value error, Invalid ISBN. Must be a 10-digit ISBN-10 (last digit may be X) "
        "or a 13-digit ISBN-13 starting with 978 or 979. Hyphens and spaces are ignored."
    )


# ---------------------------------------------------------------------------
# LoanRequest – borrower_id boundaries
# ---------------------------------------------------------------------------


def test_borrow_borrower_id_zero_returns_422(book_client, make_book):
    book = make_book()

    assert book_client.borrow_book(book["id"], 0).status_code == 422


def test_borrow_borrower_id_negative_returns_422(book_client, make_book):
    book = make_book()

    assert book_client.borrow_book(book["id"], -1).status_code == 422


def test_borrow_borrower_id_one_is_valid_gt_constraint(book_client, make_book):
    # borrower_id=1 satisfies gt=0; borrower doesn't exist → 404, not 422
    book = make_book()

    assert book_client.borrow_book(book["id"], 1).status_code == 404


@pytest.mark.parametrize("borrower_id", [0, -1])
def test_return_borrower_id_not_positive_returns_422(book_client, make_book, borrower_id: int):
    book = make_book()

    assert book_client.return_book(book["id"], borrower_id).status_code == 422


# ---------------------------------------------------------------------------
# BorrowerCreate – name boundaries
# ---------------------------------------------------------------------------


def test_borrower_name_empty_string_returns_422(borrower_client):
    assert borrower_client.create_borrower(borrower_payload(name="")).status_code == 422


def test_borrower_name_at_max_length_returns_201(borrower_client):
    assert borrower_client.create_borrower(borrower_payload(name="C" * 255)).status_code == 201


def test_borrower_name_exceeds_max_length_returns_422(borrower_client):
    assert borrower_client.create_borrower(borrower_payload(name="C" * 256)).status_code == 422


# ---------------------------------------------------------------------------
# BorrowerCreate – email boundaries
# ---------------------------------------------------------------------------


def test_borrower_email_no_at_sign_returns_422(borrower_client):
    assert borrower_client.create_borrower(borrower_payload(email="notanemail")).status_code == 422


def test_borrower_email_missing_domain_returns_422(borrower_client):
    assert borrower_client.create_borrower(borrower_payload(email="bob@")).status_code == 422


def test_borrower_email_whitespace_only_returns_422(borrower_client):
    assert borrower_client.create_borrower(borrower_payload(email="   ")).status_code == 422


# ---------------------------------------------------------------------------
# SQL injection resistance
#
# These tests send classic SQL injection payloads in string fields and verify
# that the API never crashes (no 500) and never leaks unintended data.
# They treat the application as a black box: the goal is not to test SQLAlchemy
# internals, but to establish a regression baseline — if the DB layer is ever
# replaced or bypassed, these tests will catch it immediately.
# ---------------------------------------------------------------------------

_SQL_PAYLOADS = [
    "' OR '1'='1",  # tautology — tries to match every row
    "'; DROP TABLE books;--",  # stacked query — tries to destroy a table
    "' UNION SELECT * FROM borrowers --",  # union — tries to read another table
    "' OR 1=1--",  # comment-terminated tautology
    "\\'; DROP TABLE books;--",  # escaped quote variant
]


def test_sql_injection_in_book_title_does_not_crash(book_client):
    """Injecting SQL into title must never return 500."""
    for payload in _SQL_PAYLOADS:
        response = book_client.create_book(book_payload(title=payload))

        assert response.status_code != 500, f"500 on title payload: {payload!r}"


def test_sql_injection_in_book_title_does_not_leak_data(book_client, make_book):
    """An injection payload is stored as a literal string and changes nothing else."""
    real = make_book(title="Real Book")

    for payload in _SQL_PAYLOADS:
        created = book_client.create_book(book_payload(title=payload))
        assert created.status_code == 201
        assert book_client.get_book(created.json()["id"]).json()["title"] == payload

    books = book_client.list_books().json()
    # the tables still exist, and exactly the seeded book and the injected ones are listed
    assert len(books) == 1 + len(_SQL_PAYLOADS)
    assert books[0] == real  # the seeded row is untouched


def test_sql_injection_in_book_author_does_not_crash(book_client):
    """Injecting SQL into author must never return 500."""
    for payload in _SQL_PAYLOADS:
        response = book_client.create_book(book_payload(author=payload))

        assert response.status_code != 500, f"500 on author payload: {payload!r}"


def test_sql_injection_in_borrower_name_does_not_crash(borrower_client):
    """Injecting SQL into borrower name must never return 500."""
    for payload in _SQL_PAYLOADS:
        response = borrower_client.create_borrower(borrower_payload(name=payload))

        assert response.status_code != 500, f"500 on name payload: {payload!r}"


def test_sql_injection_in_borrower_email_does_not_crash(borrower_client):
    """Injecting SQL into borrower email is blocked by EmailStr validation (422),
    never by a DB error (500)."""
    for payload in _SQL_PAYLOADS:
        response = borrower_client.create_borrower(borrower_payload(email=payload))

        # EmailStr rejects these as malformed — we just confirm no 500
        assert response.status_code != 500, f"500 on email payload: {payload!r}"


def test_sql_injection_in_borrow_endpoint_does_not_crash(book_client, make_book):
    """Integer field (borrower_id) with SQL-like string must return 422, not 500."""
    book = make_book()

    response = book_client.borrow_book(book["id"], "1; DROP TABLE borrowers;--")

    # Pydantic rejects non-integer borrower_id with 422
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# HTTP-level robustness
#
# These tests verify correct API behaviour for malformed or unusual HTTP
# requests, independent of business logic. They treat the application as a
# black box and document the current contract so regressions are caught if
# the framework or middleware stack changes. They use the raw client because the
# API clients only ever send well-formed requests.
# ---------------------------------------------------------------------------


def test_missing_content_type_returns_422(client):
    """POST without Content-Type header should be rejected with 422."""
    response = client.post(
        "/books/",
        content='{"title":"X","author":"Y","isbn":"978-0-13-235088-4"}',
    )
    assert response.status_code == 422


def test_wrong_content_type_returns_422(client):
    """POST with Content-Type: text/plain instead of application/json returns 422."""
    response = client.post(
        "/books/",
        content="title=X&author=Y",
        headers={"Content-Type": "text/plain"},
    )
    assert response.status_code == 422


def test_malformed_json_unclosed_brace_returns_422(client):
    """JSON with an unclosed brace cannot be parsed and returns 422."""
    response = client.post(
        "/books/",
        content='{"title":"X","author":"Y"',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422


def test_malformed_json_plain_text_returns_422(client):
    """Plain text sent as application/json returns 422."""
    response = client.post(
        "/books/",
        content="not json at all",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422


def test_empty_body_returns_422(client):
    """An empty request body returns 422 — required fields are missing."""
    response = client.post(
        "/books/",
        content="",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422


def test_duplicate_json_key_last_value_wins(client):
    """When a JSON object contains duplicate keys, Python's json parser keeps
    the last value. This is spec-compliant behaviour (RFC 8259 leaves it
    undefined); we document it here so the contract is explicit.
    """
    response = client.post(
        "/books/",
        content='{"title":"first","title":"last","author":"Author","isbn":"978-0-13-235088-4"}',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 201
    assert response.json()["title"] == "last"
