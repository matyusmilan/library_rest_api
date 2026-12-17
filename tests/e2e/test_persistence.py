"""Data written through the API survives a server restart."""


def test_books_borrowers_and_loans_survive_a_restart(
    server, book_client, borrower_client, make_book, make_borrower, lend
):
    book = make_book(total_copies=3)
    reader = make_borrower()
    lend(book, reader)

    server.restart()

    assert book_client.get_book(book["id"]).json()["available_copies"] == 2
    assert borrower_client.get_borrower(reader["id"]).json() == reader
    assert [held["id"] for held in borrower_client.list_borrowed_books(reader["id"]).json()] == [
        book["id"]
    ]


def test_the_lending_rules_still_hold_after_a_restart(
    server, book_client, make_book, make_borrower, lend
):
    book = make_book()
    reader = make_borrower()
    lend(book, reader)

    server.restart()

    assert book_client.borrow_book(book["id"], reader["id"]).status_code == 409
    assert book_client.return_book(book["id"], reader["id"]).status_code == 200


def test_a_restart_does_not_recreate_or_clear_existing_tables(server, book_client, make_book):
    book = make_book()

    server.restart()
    server.restart()

    assert book_client.list_books().json() == [book]
