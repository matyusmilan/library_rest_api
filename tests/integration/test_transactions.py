"""
Transaction behaviour: a request that fails leaves no trace of the work it had started.

Run on SQLite and on PostgreSQL. PostgreSQL refuses every statement in a transaction after
an error until it is rolled back, so these also prove that each failure path rolls back.
"""

import pytest

from tests.support.builders import book_payload


@pytest.fixture
def client(backend_client):
    return backend_client


def test_delete_stopped_by_an_active_loan_keeps_the_returned_history(
    book_client, borrower_client, make_book, make_borrower, lend, give_back
):
    book = make_book(total_copies=2)
    returned_to, holder = make_borrower(), make_borrower()
    lend(book, returned_to)
    give_back(book, returned_to)
    lend(book, holder)

    assert book_client.delete_book(book["id"]).status_code == 409

    assert book_client.get_book(book["id"]).status_code == 200
    assert len(borrower_client.list_loans(returned_to["id"]).json()) == 1  # not deleted with it


def test_borrower_delete_stopped_by_an_active_loan_keeps_the_returned_history(
    borrower_client, make_book, make_borrower, lend, give_back
):
    borrower = make_borrower()
    returned, held = make_book(), make_book()
    lend(returned, borrower)
    give_back(returned, borrower)
    lend(held, borrower)

    assert borrower_client.delete_borrower(borrower["id"]).status_code == 409

    assert len(borrower_client.list_loans(borrower["id"]).json()) == 2


def test_second_borrow_by_the_same_borrower_changes_nothing(
    book_client, borrower_client, make_book, make_borrower, lend
):
    book = make_book(total_copies=3)
    borrower = make_borrower()
    lend(book, borrower)

    assert book_client.borrow_book(book["id"], borrower["id"]).status_code == 409

    assert book_client.get_book(book["id"]).json()["available_copies"] == 2
    assert len(borrower_client.list_loans(borrower["id"]).json()) == 1


def test_borrow_of_a_fully_lent_book_changes_nothing(
    book_client, borrower_client, make_book, make_borrower, lend
):
    book = make_book(total_copies=1)
    lend(book, make_borrower())
    waiting = make_borrower()

    assert book_client.borrow_book(book["id"], waiting["id"]).status_code == 409

    assert borrower_client.list_loans(waiting["id"]).json() == []


def test_the_api_keeps_working_after_a_failed_insert(book_client):
    payload = book_payload()
    assert book_client.create_book(payload).status_code == 201

    assert book_client.create_book(payload).status_code == 409  # duplicate ISBN

    assert book_client.create_book(book_payload()).status_code == 201
