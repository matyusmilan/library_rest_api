"""OpenAPI `links` that tell a client (or Schemathesis) which operation can follow which.

The operation IDs are FastAPI's generated ones. A test checks that every ID used here exists
in the OpenAPI document, so a renamed route cannot leave a dangling link.
"""

from typing import Any

_CREATED_ID = "$response.body#/id"


def _book_link(operation_id: str, description: str) -> dict[str, Any]:
    return {
        "operationId": operation_id,
        "parameters": {"book_id": _CREATED_ID},
        "description": description,
    }


def _borrower_link(operation_id: str, description: str) -> dict[str, Any]:
    return {
        "operationId": operation_id,
        "parameters": {"borrower_id": _CREATED_ID},
        "description": description,
    }


def _borrower_in_body_link(operation_id: str, description: str) -> dict[str, Any]:
    return {
        "operationId": operation_id,
        "parameters": {"book_id": "$request.path.book_id"},
        "requestBody": {"borrower_id": "$request.body#/borrower_id"},
        "description": description,
    }


BOOK_CREATED_LINKS: dict[str, Any] = {
    "GetBook": _book_link("get_book_books__book_id__get", "Read the new book."),
    "UpdateBook": _book_link("update_book_books__book_id__patch", "Edit the new book."),
    "DeleteBook": _book_link("delete_book_books__book_id__delete", "Delete the new book."),
    "BorrowBook": _book_link("borrow_book_books__book_id__borrow_post", "Borrow the new book."),
}

BOOK_BORROWED_LINKS: dict[str, Any] = {
    "ReturnBook": _borrower_in_body_link(
        "return_book_books__book_id__return_post", "Return the copy the same borrower just took."
    ),
}

BORROWER_CREATED_LINKS: dict[str, Any] = {
    "GetBorrower": _borrower_link(
        "get_borrower_borrowers__borrower_id__get", "Read the new borrower."
    ),
    "UpdateBorrower": _borrower_link(
        "update_borrower_borrowers__borrower_id__patch", "Edit the new borrower."
    ),
    "DeleteBorrower": _borrower_link(
        "delete_borrower_borrowers__borrower_id__delete", "Delete the new borrower."
    ),
    "ListBorrowerLoans": _borrower_link(
        "list_borrower_loans_borrowers__borrower_id__loans_get", "List the borrower's loans."
    ),
    "GetBorrowedBooks": _borrower_link(
        "get_borrowed_books_borrowers__borrower_id__books_get", "List the borrowed books."
    ),
}
