"""
Integration tests for lending: multiple copies, borrow and return.

Business rules covered here:
  * A title can have several interchangeable copies; each borrow takes one.
  * A borrower may hold at most ONE copy of a title at a time.
  * Returning a copy makes it available again; a repeated return is rejected.
  * available_copies == total_copies - (number of active loans) at all times.
"""

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _available(book_client, book_id: int) -> int:
    return book_client.get_book(book_id).json()["available_copies"]


def _held_book_ids(borrower_client, borrower_id: int) -> list[int]:
    return [b["id"] for b in borrower_client.list_borrowed_books(borrower_id).json()]


# ---------------------------------------------------------------------------
# Multiple copies
# ---------------------------------------------------------------------------


def test_each_borrow_takes_one_copy(book_client, make_book, make_borrower):
    book = make_book(total_copies=3)
    first, second = make_borrower(), make_borrower()

    assert book_client.borrow_book(book["id"], first["id"]).json()["available_copies"] == 2
    assert book_client.borrow_book(book["id"], second["id"]).json()["available_copies"] == 1


def test_borrow_returns_409_when_all_copies_are_out(
    book_client, borrower_client, make_book, make_borrower, lend
):
    book = make_book(total_copies=2)
    first, second, third = make_borrower(), make_borrower(), make_borrower()
    lend(book, first)
    lend(book, second)

    response = book_client.borrow_book(book["id"], third["id"])

    assert response.status_code == 409
    assert _available(book_client, book["id"]) == 0
    assert _held_book_ids(borrower_client, third["id"]) == []  # no loan was left behind


# ---------------------------------------------------------------------------
# Rule: one copy per title per borrower
# ---------------------------------------------------------------------------


def test_borrower_cannot_hold_two_copies_of_the_same_title(
    book_client, make_book, make_borrower, lend
):
    book = make_book(total_copies=3)
    borrower = make_borrower()
    lend(book, borrower)

    response = book_client.borrow_book(book["id"], borrower["id"])

    assert response.status_code == 409
    assert _available(book_client, book["id"]) == 2  # the rejected borrow took no copy


def test_borrower_can_hold_different_titles_at_once(
    borrower_client, make_book, make_borrower, lend
):
    first, second = make_book(), make_book()
    borrower = make_borrower()

    lend(first, borrower)
    lend(second, borrower)

    assert sorted(_held_book_ids(borrower_client, borrower["id"])) == sorted(
        [first["id"], second["id"]]
    )


# ---------------------------------------------------------------------------
# Return
# ---------------------------------------------------------------------------


def test_return_makes_the_copy_available_again(
    book_client, borrower_client, make_book, make_borrower, lend
):
    book = make_book()
    borrower = make_borrower()
    lend(book, borrower)

    response = book_client.return_book(book["id"], borrower["id"])

    assert response.status_code == 200
    assert response.json()["available_copies"] == 1
    assert _held_book_ids(borrower_client, borrower["id"]) == []


def test_borrower_can_borrow_again_after_returning(
    book_client, make_book, make_borrower, lend, give_back
):
    book = make_book()
    borrower = make_borrower()
    lend(book, borrower)
    give_back(book, borrower)

    assert book_client.borrow_book(book["id"], borrower["id"]).status_code == 200


def test_returned_copy_can_be_borrowed_by_someone_else(
    book_client, make_book, make_borrower, lend, give_back
):
    book = make_book()  # a single copy
    first, second = make_borrower(), make_borrower()
    lend(book, first)
    assert book_client.borrow_book(book["id"], second["id"]).status_code == 409

    give_back(book, first)

    assert book_client.borrow_book(book["id"], second["id"]).status_code == 200


def test_return_without_an_active_loan_returns_404(book_client, make_book, make_borrower):
    book = make_book()
    borrower = make_borrower()

    response = book_client.return_book(book["id"], borrower["id"])

    assert response.status_code == 404
    assert _available(book_client, book["id"]) == 1  # nothing was added


def test_repeated_return_returns_404_and_does_not_inflate_copies(
    book_client, make_book, make_borrower, lend, give_back
):
    book = make_book()
    borrower = make_borrower()
    lend(book, borrower)
    give_back(book, borrower)

    response = book_client.return_book(book["id"], borrower["id"])

    assert response.status_code == 404
    assert _available(book_client, book["id"]) == 1  # not 2


def test_return_of_unknown_book_returns_404(book_client, make_borrower):
    borrower = make_borrower()

    assert book_client.return_book(9999, borrower["id"]).status_code == 404


def test_return_by_unknown_borrower_returns_404(book_client, make_book):
    book = make_book()

    assert book_client.return_book(book["id"], 9999).status_code == 404


def test_returning_one_title_keeps_the_borrowers_other_loans(
    book_client, borrower_client, make_book, make_borrower, lend
):
    first, second = make_book(), make_book()
    borrower = make_borrower()
    lend(first, borrower)
    lend(second, borrower)

    response = book_client.return_book(first["id"], borrower["id"])

    assert response.status_code == 200
    assert _held_book_ids(borrower_client, borrower["id"]) == [second["id"]]
    assert _available(book_client, first["id"]) == 1
    assert _available(book_client, second["id"]) == 0  # still lent out


# ---------------------------------------------------------------------------
# Invariant
# ---------------------------------------------------------------------------


def test_available_copies_equals_total_minus_active_loans(
    book_client, borrower_client, make_book, make_borrower, lend, give_back
):
    book = make_book(total_copies=3)
    borrowers = [make_borrower() for _ in range(3)]
    for borrower in borrowers:
        lend(book, borrower)
    give_back(book, borrowers[1])

    holders = [b for b in borrowers if book["id"] in _held_book_ids(borrower_client, b["id"])]

    assert len(holders) == 2  # only the borrower who returned lost the book
    assert _available(book_client, book["id"]) == book["total_copies"] - len(holders)
