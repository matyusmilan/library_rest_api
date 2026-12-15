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

from app.database import get_db
from app.main import create_app

ROUNDS = 15
WORKERS = 8

# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def file_client(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'concurrency.db'}", connect_args={"check_same_thread": False}
    )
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
    engine.dispose()


def _create_book(client: TestClient, n: int, copies: int) -> dict:
    payload = {
        "title": f"Book {n}",
        "author": "A",
        "isbn": f"978000000{n:04d}",
        "total_copies": copies,
    }
    response = client.post("/books/", json=payload)
    assert response.status_code == 201
    return response.json()


def _create_borrowers(client: TestClient, count: int) -> list[int]:
    ids = []
    for n in range(count):
        response = client.post("/borrowers/", json={"name": f"U{n}", "email": f"u{n}@example.com"})
        assert response.status_code == 201
        ids.append(response.json()["id"])
    return ids


def _run_together(calls):
    """Start every callable at the same time and return their results in order."""
    with ThreadPoolExecutor(max_workers=len(calls)) as pool:
        futures = [pool.submit(call) for call in calls]
        return [future.result() for future in futures]


def _borrow(client, book_id, borrower_id):
    return client.post(f"/books/{book_id}/borrow", json={"borrower_id": borrower_id})


def _active_loans(client, book_id, borrower_ids) -> int:
    return sum(
        any(b["id"] == book_id for b in client.get(f"/borrowers/{borrower_id}/books").json())
        for borrower_id in borrower_ids
    )


# ---------------------------------------------------------------------------
# Borrowing the last copies
# ---------------------------------------------------------------------------


def test_concurrent_borrows_never_hand_out_more_copies_than_exist(file_client: TestClient):
    borrowers = _create_borrowers(file_client, WORKERS)
    copies = 3

    for round_no in range(ROUNDS):
        book = _create_book(file_client, round_no, copies)

        responses = _run_together(
            [lambda b=b: _borrow(file_client, book["id"], b) for b in borrowers]
        )

        codes = Counter(r.status_code for r in responses)
        assert codes == {200: copies, 409: WORKERS - copies}, f"round {round_no}: {dict(codes)}"
        assert file_client.get(f"/books/{book['id']}").json()["available_copies"] == 0
        assert _active_loans(file_client, book["id"], borrowers) == copies


def test_the_same_borrower_racing_with_themselves_gets_one_copy(file_client: TestClient):
    # Only the partial unique index stops this: both requests see a free copy and no loan yet.
    borrower = _create_borrowers(file_client, 1)[0]

    for round_no in range(ROUNDS):
        book = _create_book(file_client, round_no, copies=5)

        responses = _run_together([lambda: _borrow(file_client, book["id"], borrower)] * 4)

        codes = Counter(r.status_code for r in responses)
        assert codes == {200: 1, 409: 3}, f"round {round_no}: {dict(codes)}"
        assert file_client.get(f"/books/{book['id']}").json()["available_copies"] == 4


def test_concurrent_returns_of_one_loan_free_exactly_one_copy(file_client: TestClient):
    borrower = _create_borrowers(file_client, 1)[0]

    for round_no in range(ROUNDS):
        book = _create_book(file_client, round_no, copies=2)
        assert _borrow(file_client, book["id"], borrower).status_code == 200

        responses = _run_together(
            [
                lambda: file_client.post(
                    f"/books/{book['id']}/return", json={"borrower_id": borrower}
                )
            ]
            * 4
        )

        codes = Counter(r.status_code for r in responses)
        assert codes == {200: 1, 404: 3}, f"round {round_no}: {dict(codes)}"
        assert file_client.get(f"/books/{book['id']}").json()["available_copies"] == 2  # not 3+


# ---------------------------------------------------------------------------
# Deleting while borrowing
# ---------------------------------------------------------------------------


def test_delete_racing_with_a_borrow_has_only_two_valid_outcomes(file_client: TestClient):
    borrower = _create_borrowers(file_client, 1)[0]
    outcomes = Counter()

    for round_no in range(ROUNDS * 2):
        book = _create_book(file_client, round_no, copies=1)

        deleted, borrowed = _run_together(
            [
                lambda: file_client.delete(f"/books/{book['id']}"),
                lambda: _borrow(file_client, book["id"], borrower),
            ]
        )

        outcome = (deleted.status_code, borrowed.status_code)
        outcomes[outcome] += 1
        assert outcome in {(204, 404), (409, 200)}, f"round {round_no}: {outcome}"
        if outcome == (409, 200):  # the borrow won, so the book must still exist and be on loan
            assert file_client.get(f"/books/{book['id']}").json()["available_copies"] == 0
            file_client.post(f"/books/{book['id']}/return", json={"borrower_id": borrower})
        else:  # the delete won, so the book is gone
            assert file_client.get(f"/books/{book['id']}").status_code == 404


# ---------------------------------------------------------------------------
# Resizing the stock while borrowing
# ---------------------------------------------------------------------------


def test_resizing_during_borrows_keeps_the_copy_counts_consistent(file_client: TestClient):
    borrowers = _create_borrowers(file_client, WORKERS)

    for round_no in range(ROUNDS):
        book = _create_book(file_client, round_no, copies=4)
        new_total = 2 + round_no % 3  # 2, 3 or 4: sometimes below what may be on loan

        responses = _run_together(
            [lambda b=b: _borrow(file_client, book["id"], b) for b in borrowers]
            + [lambda: file_client.patch(f"/books/{book['id']}", json={"total_copies": new_total})]
        )

        statuses = [r.status_code for r in responses]
        assert not [s for s in statuses if s >= 500], f"round {round_no}: {statuses}"
        assert set(statuses) <= {200, 409}

        final = file_client.get(f"/books/{book['id']}").json()
        on_loan = _active_loans(file_client, book["id"], borrowers)
        assert final["available_copies"] == final["total_copies"] - on_loan, f"round {round_no}"
        assert 0 <= final["available_copies"] <= final["total_copies"]
