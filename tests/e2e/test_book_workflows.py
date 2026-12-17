"""A whole lending journey through a real server."""


def test_borrow_and_return_journey(book_client, borrower_client, make_book, make_borrower):
    book = make_book(total_copies=2)
    reader = make_borrower()

    borrowed = book_client.borrow_book(book["id"], reader["id"])
    holding = borrower_client.list_borrowed_books(reader["id"])
    returned = book_client.return_book(book["id"], reader["id"])
    history = borrower_client.list_loans(reader["id"])

    assert borrowed.status_code == 200
    assert borrowed.json()["available_copies"] == 1
    assert [held["id"] for held in holding.json()] == [book["id"]]
    assert returned.json()["available_copies"] == 2
    assert [loan["returned_at"] is not None for loan in history.json()] == [True]


def test_a_second_borrow_by_the_same_reader_is_refused(book_client, make_book, make_borrower, lend):
    book = make_book(total_copies=2)
    reader = make_borrower()
    lend(book, reader)

    response = book_client.borrow_book(book["id"], reader["id"])

    assert response.status_code == 409
