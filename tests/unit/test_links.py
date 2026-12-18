"""
Unit tests for the helpers that build the OpenAPI `links`.

The link dictionaries are built when `app.routers` is imported, before any test runs, so mutation
testing could not tell which test covers them. Calling the helpers directly here does that, and
checks the exact shape a client (or Schemathesis) reads.
"""

from app.routers.links import (
    BOOK_BORROWED_LINKS,
    BOOK_CREATED_LINKS,
    BORROWER_CREATED_LINKS,
    _book_link,
    _borrower_in_body_link,
    _borrower_link,
)


def test_book_link_passes_the_created_id_as_book_id():
    assert _book_link("get_book", "Read it.") == {
        "operationId": "get_book",
        "parameters": {"book_id": "$response.body#/id"},
        "description": "Read it.",
    }


def test_borrower_link_passes_the_created_id_as_borrower_id():
    assert _borrower_link("get_borrower", "Read them.") == {
        "operationId": "get_borrower",
        "parameters": {"borrower_id": "$response.body#/id"},
        "description": "Read them.",
    }


def test_borrower_in_body_link_reuses_the_book_in_the_path_and_the_borrower_in_the_body():
    assert _borrower_in_body_link("return_book", "Give it back.") == {
        "operationId": "return_book",
        "parameters": {"book_id": "$request.path.book_id"},
        "requestBody": {"borrower_id": "$request.body#/borrower_id"},
        "description": "Give it back.",
    }


def test_each_response_offers_the_follow_up_operations_for_its_resource():
    assert set(BOOK_CREATED_LINKS) == {"GetBook", "UpdateBook", "DeleteBook", "BorrowBook"}
    assert set(BOOK_BORROWED_LINKS) == {"ReturnBook"}
    assert set(BORROWER_CREATED_LINKS) == {
        "GetBorrower",
        "UpdateBorrower",
        "DeleteBorrower",
        "ListBorrowerLoans",
        "GetBorrowedBooks",
    }
