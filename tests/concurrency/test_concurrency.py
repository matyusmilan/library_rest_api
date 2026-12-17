"""
Concurrency tests.

The other integration tests share one in-memory connection, so they cannot expose a race.
These use a file-based SQLite database, several connections and real threads, so the
conditional UPDATE/DELETE statements and the database constraints are exercised for real.

A race cannot be ruled out by a test, only caught with high probability: each scenario
repeats many rounds. If one of these ever fails, treat it as a real concurrency bug.
"""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import create_app

ROUNDS = 15
WORKERS = 8

# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


@pytest.fixture(params=["sqlite", pytest.param("postgresql", marks=pytest.mark.postgres)])
def engine(request, tmp_path):
    """The same scenarios run on both backends, so their differences are visible."""
    if request.param == "sqlite":
        engine = create_engine(
            f"sqlite:///{tmp_path / 'concurrency.db'}", connect_args={"check_same_thread": False}
        )
    else:
        engine = create_engine(request.getfixturevalue("postgres_url"), pool_size=WORKERS)
    yield engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture
def file_client(engine):
    sessions = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def get_test_db():
        db = sessions()
        try:
            yield db
        finally:
            db.close()

    app = create_app(configure_telemetry=False, db_engine=engine)
    app.dependency_overrides[get_db] = get_test_db
    with TestClient(app) as client:
        yield client


@pytest.fixture
def client(file_client):
    """Override the shared `client` so book_client, make_book, lend... use the file database."""
    return file_client


def _run_together(calls):
    """Start every callable at the same time and return their results in order."""
    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        futures = [pool.submit(call) for call in calls]
        return [future.result() for future in futures]


def _active_loans(borrower_client, book_id, borrowers) -> int:
    return sum(
        any(b["id"] == book_id for b in borrower_client.list_borrowed_books(borrower["id"]).json())
        for borrower in borrowers
    )


# ---------------------------------------------------------------------------
# Borrowing the last copies
# ---------------------------------------------------------------------------


def test_concurrent_borrows_never_hand_out_more_copies_than_exist(
    book_client, borrower_client, make_book, make_borrower
):
    borrowers = [make_borrower() for _ in range(WORKERS)]
    copies = 3

    for round_no in range(ROUNDS):
        book = make_book(total_copies=copies)

        responses = _run_together(
            [lambda b=b: book_client.borrow_book(book["id"], b["id"]) for b in borrowers]
        )

        codes = Counter(r.status_code for r in responses)
        assert codes == {200: copies, 409: WORKERS - copies}, f"round {round_no}: {dict(codes)}"
        assert book_client.get_book(book["id"]).json()["available_copies"] == 0
        assert _active_loans(borrower_client, book["id"], borrowers) == copies


def test_the_same_borrower_racing_with_themselves_gets_one_copy(
    book_client, make_book, make_borrower
):
    # Only the partial unique index stops this: both requests see a free copy and no loan yet.
    borrower = make_borrower()

    for round_no in range(ROUNDS):
        book = make_book(total_copies=5)

        responses = _run_together([lambda: book_client.borrow_book(book["id"], borrower["id"])] * 4)

        codes = Counter(r.status_code for r in responses)
        assert codes == {200: 1, 409: 3}, f"round {round_no}: {dict(codes)}"
        assert book_client.get_book(book["id"]).json()["available_copies"] == 4


def test_concurrent_returns_of_one_loan_free_exactly_one_copy(
    book_client, make_book, make_borrower, lend
):
    borrower = make_borrower()

    for round_no in range(ROUNDS):
        book = make_book(total_copies=2)
        lend(book, borrower)

        responses = _run_together([lambda: book_client.return_book(book["id"], borrower["id"])] * 4)

        codes = Counter(r.status_code for r in responses)
        assert codes == {200: 1, 404: 3}, f"round {round_no}: {dict(codes)}"
        assert book_client.get_book(book["id"]).json()["available_copies"] == 2  # not 3+


# ---------------------------------------------------------------------------
# Deleting while borrowing
# ---------------------------------------------------------------------------


def test_delete_racing_with_a_borrow_has_only_two_valid_outcomes(
    book_client, make_book, make_borrower, give_back
):
    borrower = make_borrower()

    for round_no in range(ROUNDS * 2):
        book = make_book(total_copies=1)

        deleted, borrowed = _run_together(
            [
                lambda: book_client.delete_book(book["id"]),
                lambda: book_client.borrow_book(book["id"], borrower["id"]),
            ]
        )

        outcome = (deleted.status_code, borrowed.status_code)
        assert outcome in {(204, 404), (409, 200)}, f"round {round_no}: {outcome}"
        if outcome == (409, 200):  # the borrow won, so the book must still exist and be on loan
            assert book_client.get_book(book["id"]).json()["available_copies"] == 0
            give_back(book, borrower)
        else:  # the delete won, so the book is gone
            assert book_client.get_book(book["id"]).status_code == 404


# ---------------------------------------------------------------------------
# Resizing the stock while borrowing
# ---------------------------------------------------------------------------


def test_resizing_during_borrows_keeps_the_copy_counts_consistent(
    book_client, borrower_client, make_book, make_borrower
):
    borrowers = [make_borrower() for _ in range(WORKERS)]

    for round_no in range(ROUNDS):
        book = make_book(total_copies=4)
        new_total = 2 + round_no % 3  # 2, 3 or 4: sometimes below what may be on loan

        responses = _run_together(
            [lambda b=b: book_client.borrow_book(book["id"], b["id"]) for b in borrowers]
            + [lambda: book_client.update_book(book["id"], {"total_copies": new_total})]
        )

        statuses = [r.status_code for r in responses]
        assert not [s for s in statuses if s >= 500], f"round {round_no}: {statuses}"
        assert set(statuses) <= {200, 409}

        final = book_client.get_book(book["id"]).json()
        on_loan = _active_loans(borrower_client, book["id"], borrowers)
        assert final["available_copies"] == final["total_copies"] - on_loan, f"round {round_no}"
        assert 0 <= final["available_copies"] <= final["total_copies"]
