"""
Integration tests for changing and removing records: PATCH and DELETE on
/books/{id} and /borrowers/{id}.
"""

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _held_book_ids(borrower_client, borrower_id: int) -> list[int]:
    return [b["id"] for b in borrower_client.list_borrowed_books(borrower_id).json()]


# ---------------------------------------------------------------------------
# PATCH /books/{id}
# ---------------------------------------------------------------------------


def test_patch_book_changes_only_the_sent_fields(book_client, make_book):
    book = make_book()

    response = book_client.update_book(book["id"], {"title": "New title"})

    assert response.status_code == 200
    assert response.json() == {**book, "title": "New title"}


def test_patch_book_isbn_of_another_book_returns_409(book_client, make_book):
    first, second = make_book(), make_book()

    response = book_client.update_book(second["id"], {"isbn": first["isbn"]})

    assert response.status_code == 409
    assert book_client.get_book(second["id"]).json()["isbn"] == second["isbn"]


def test_patch_book_with_its_own_isbn_is_not_a_conflict(book_client, make_book):
    book = make_book()

    response = book_client.update_book(book["id"], {"isbn": book["isbn"], "title": "T"})

    assert response.status_code == 200


def test_patch_book_to_a_new_isbn(book_client, make_book):
    book = make_book()

    response = book_client.update_book(book["id"], {"isbn": "0-306-40615-2"})

    assert response.json()["isbn"] == "0-306-40615-2"


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"title": None},
        {"title": ""},
        {"isbn": "notanisbn"},
        {"total_copies": 0},
        {"total_copies": 1001},
        {"total_copies": "many"},
    ],
)
def test_patch_book_with_an_invalid_body_returns_422(book_client, make_book, body: dict):
    book = make_book()

    assert book_client.update_book(book["id"], body).status_code == 422


def test_patch_unknown_book_returns_404(book_client):
    assert book_client.update_book(9999, {"title": "x"}).status_code == 404


def test_patch_total_copies_up_makes_the_new_copies_available(book_client, make_book):
    book = make_book(total_copies=1)

    body = book_client.update_book(book["id"], {"total_copies": 4}).json()

    assert (body["total_copies"], body["available_copies"]) == (4, 4)


def test_patch_total_copies_keeps_the_copies_on_loan_out_of_stock(
    book_client, make_book, make_borrower, lend
):
    book = make_book(total_copies=3)
    for _ in range(2):
        lend(book, make_borrower())  # 2 on loan, 1 free

    grown = book_client.update_book(book["id"], {"total_copies": 5}).json()
    shrunk = book_client.update_book(book["id"], {"total_copies": 2}).json()

    assert (grown["total_copies"], grown["available_copies"]) == (5, 3)
    assert (shrunk["total_copies"], shrunk["available_copies"]) == (2, 0)  # exactly the loans


def test_patch_total_copies_below_the_loans_returns_409_and_changes_nothing(
    book_client, make_book, make_borrower, lend
):
    book = make_book(total_copies=3)
    for _ in range(2):
        lend(book, make_borrower())
    before = book_client.get_book(book["id"]).json()

    response = book_client.update_book(book["id"], {"title": "New title", "total_copies": 1})

    assert response.status_code == 409
    assert book_client.get_book(book["id"]).json() == before  # the title change was rolled back too


# ---------------------------------------------------------------------------
# DELETE /books/{id}
# ---------------------------------------------------------------------------


def test_delete_book_returns_204_and_removes_it(book_client, make_book):
    book = make_book()

    response = book_client.delete_book(book["id"])

    assert response.status_code == 204
    assert response.content == b""
    assert book_client.get_book(book["id"]).status_code == 404
    assert book_client.list_books().json() == []


def test_delete_unknown_book_returns_404(book_client):
    assert book_client.delete_book(9999).status_code == 404


def test_delete_book_twice_returns_404_the_second_time(book_client, make_book):
    book = make_book()
    book_client.delete_book(book["id"])

    assert book_client.delete_book(book["id"]).status_code == 404


def test_delete_book_with_a_copy_on_loan_returns_409_and_keeps_everything(
    book_client, borrower_client, make_book, make_borrower, lend
):
    book = make_book(total_copies=2)
    borrower = make_borrower()
    lend(book, borrower)
    before = book_client.get_book(book["id"]).json()

    response = book_client.delete_book(book["id"])

    assert response.status_code == 409
    assert book_client.get_book(book["id"]).json() == before
    assert _held_book_ids(borrower_client, borrower["id"]) == [book["id"]]


def test_delete_book_after_every_copy_is_returned_succeeds(
    book_client, borrower_client, make_book, make_borrower, lend, give_back
):
    # Foreign keys are enforced, so a 204 also proves the loan history was removed with the book.
    book = make_book()
    borrower = make_borrower()
    lend(book, borrower)
    give_back(book, borrower)

    assert book_client.delete_book(book["id"]).status_code == 204
    assert borrower_client.get_borrower(borrower["id"]).status_code == 200
    assert borrower_client.list_borrowed_books(borrower["id"]).json() == []


def test_delete_book_leaves_other_loans_untouched(
    book_client, borrower_client, make_book, make_borrower, lend
):
    deleted, kept = make_book(), make_book()
    borrower = make_borrower()
    lend(kept, borrower)

    assert book_client.delete_book(deleted["id"]).status_code == 204
    assert _held_book_ids(borrower_client, borrower["id"]) == [kept["id"]]


def test_delete_book_leaves_other_books_untouched(book_client, make_book):
    deleted, kept = make_book(), make_book()

    assert book_client.delete_book(deleted["id"]).status_code == 204

    assert [b["id"] for b in book_client.list_books().json()] == [kept["id"]]


def test_patch_total_copies_leaves_other_books_untouched(book_client, make_book):
    resized, other = make_book(total_copies=2), make_book(total_copies=2)
    before = book_client.get_book(other["id"]).json()

    book_client.update_book(resized["id"], {"total_copies": 7})

    assert book_client.get_book(other["id"]).json() == before


# ---------------------------------------------------------------------------
# PATCH /borrowers/{id}
# ---------------------------------------------------------------------------


def test_patch_borrower_changes_only_the_sent_fields(borrower_client, make_borrower):
    borrower = make_borrower()

    response = borrower_client.update_borrower(borrower["id"], {"name": "New name"})

    assert response.status_code == 200
    assert response.json() == {**borrower, "name": "New name"}


def test_patch_borrower_email_of_another_borrower_returns_409(borrower_client, make_borrower):
    first, second = make_borrower(), make_borrower()

    response = borrower_client.update_borrower(second["id"], {"email": first["email"]})

    assert response.status_code == 409
    assert borrower_client.get_borrower(second["id"]).json()["email"] == second["email"]


def test_patch_borrower_with_its_own_email_is_not_a_conflict(borrower_client, make_borrower):
    borrower = make_borrower()

    response = borrower_client.update_borrower(
        borrower["id"], {"email": borrower["email"], "name": "Same email"}
    )

    assert response.status_code == 200


def test_patch_borrower_to_a_new_email(borrower_client, make_borrower):
    borrower = make_borrower()

    response = borrower_client.update_borrower(borrower["id"], {"email": "new@example.com"})

    assert response.json()["email"] == "new@example.com"


@pytest.mark.parametrize(
    "body", [{}, {"name": None}, {"email": None}, {"name": ""}, {"email": "not-an-email"}]
)
def test_patch_borrower_with_an_invalid_body_returns_422(
    borrower_client, make_borrower, body: dict
):
    borrower = make_borrower()

    assert borrower_client.update_borrower(borrower["id"], body).status_code == 422


def test_patch_unknown_borrower_returns_404(borrower_client):
    assert borrower_client.update_borrower(9999, {"name": "x"}).status_code == 404


# ---------------------------------------------------------------------------
# DELETE /borrowers/{id}
# ---------------------------------------------------------------------------


def test_delete_borrower_returns_204_and_removes_them(borrower_client, make_borrower):
    borrower = make_borrower()

    response = borrower_client.delete_borrower(borrower["id"])

    assert response.status_code == 204
    assert response.content == b""
    assert borrower_client.get_borrower(borrower["id"]).status_code == 404
    assert borrower_client.list_borrowers().json() == []


def test_delete_unknown_borrower_returns_404(borrower_client):
    assert borrower_client.delete_borrower(9999).status_code == 404


def test_delete_borrower_holding_a_book_returns_409_and_keeps_the_loan(
    book_client, borrower_client, make_book, make_borrower, lend
):
    book = make_book()
    borrower = make_borrower()
    lend(book, borrower)

    response = borrower_client.delete_borrower(borrower["id"])

    assert response.status_code == 409
    assert borrower_client.get_borrower(borrower["id"]).status_code == 200
    assert book_client.get_book(book["id"]).json()["available_copies"] == 0


def test_delete_borrower_after_returning_everything_succeeds(
    book_client, borrower_client, make_book, make_borrower, lend, give_back
):
    # Foreign keys are enforced, so a 204 also proves the loan history was removed with them.
    book = make_book()
    borrower = make_borrower()
    lend(book, borrower)
    give_back(book, borrower)

    assert borrower_client.delete_borrower(borrower["id"]).status_code == 204
    assert book_client.get_book(book["id"]).json()["available_copies"] == 1


def test_delete_borrower_leaves_other_borrowers_loans_untouched(
    borrower_client, make_book, make_borrower, lend
):
    book = make_book(total_copies=2)
    leaving, staying = make_borrower(), make_borrower()
    lend(book, staying)

    assert borrower_client.delete_borrower(leaving["id"]).status_code == 204
    assert _held_book_ids(borrower_client, staying["id"]) == [book["id"]]


def test_delete_borrower_leaves_other_borrowers_untouched(borrower_client, make_borrower):
    deleted, kept = make_borrower(), make_borrower()

    assert borrower_client.delete_borrower(deleted["id"]).status_code == 204

    assert [b["id"] for b in borrower_client.list_borrowers().json()] == [kept["id"]]


def test_delete_borrower_keeps_the_loan_history_of_other_borrowers(
    borrower_client, make_book, make_borrower, lend, give_back
):
    book = make_book(total_copies=2)
    leaving, staying = make_borrower(), make_borrower()
    for borrower in (leaving, staying):
        lend(book, borrower)
        give_back(book, borrower)

    assert borrower_client.delete_borrower(leaving["id"]).status_code == 204

    assert len(borrower_client.list_loans(staying["id"]).json()) == 1
