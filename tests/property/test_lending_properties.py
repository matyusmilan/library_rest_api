"""Property-based tests of the lending rules, with a Hypothesis state machine.

Hypothesis generates sequences of operations (create, borrow, return, resize, delete) against
the real API and an in-memory database. A small model of the expected state runs alongside:
every response status is predicted from the model, and after every step the whole API state
must equal the model. A failing sequence is shrunk to the shortest one that still fails.

Properties checked:
- `available_copies` is never negative and never above `total_copies`.
- Active loans of a title never outnumber its copies, and `available == total - active loans`.
- A borrower never holds two copies of the same title.
- A title can be borrowed again after it was returned.
- A request that fails (4xx) leaves the state of the database unchanged.
"""

from dataclasses import dataclass, field

from fastapi.testclient import TestClient
from httpx2 import Response
from hypothesis import event, settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
)
from sqlalchemy import create_engine, select
from sqlalchemy.pool import StaticPool

from app.database import Base
from app.main import create_app
from tests.support.builders import book_payload, borrower_payload
from tests.support.clients import BookClient, BorrowerClient

INDEX = st.integers(min_value=0, max_value=50)  # reduced modulo the size of the pool
PAGE = {"limit": 100}  # a run creates far fewer than 100 books or borrowers


Snapshot = dict[str, list[tuple]]  # table name -> rows


@dataclass
class ModelBook:
    total_copies: int
    borrower_ids: set[int] = field(default_factory=set)  # active loans


class LendingMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        app = create_app(configure_telemetry=False, db_engine=self.engine)
        self.http = TestClient(app)
        self.http.__enter__()
        self.book_client = BookClient(self.http)
        self.borrower_client = BorrowerClient(self.http)
        self.model_books: dict[int, ModelBook] = {}
        self.model_borrower_ids: set[int] = set()
        self.deleted_book_ids: list[int] = []  # kept to exercise the 404 paths
        self.deleted_borrower_ids: list[int] = []

    def teardown(self) -> None:
        self.http.__exit__(None, None, None)
        Base.metadata.drop_all(bind=self.engine)
        self.engine.dispose()

    # --- observing the real state -------------------------------------------------------------

    def snapshot(self) -> Snapshot:
        """Every row of every table, read straight from the database."""
        with self.engine.connect() as connection:
            return {
                table.name: [
                    tuple(row)
                    for row in connection.execute(select(table).order_by(*table.primary_key))
                ]
                for table in Base.metadata.sorted_tables
            }

    def check(self, operation: str, response: Response, expected: int, before: Snapshot) -> None:
        """The status is the one the model predicts, and a failure left the state as it was."""
        status = response.status_code
        event(f"{operation}: {status}")  # shown by --hypothesis-show-statistics
        assert status == expected, response.text
        if status >= 400:
            assert self.snapshot() == before, f"a {status} response changed the state"

    # --- choosing what an operation works on ----------------------------------------------------

    @staticmethod
    def pick(index: int, likely: list[int], unlikely: list[int]) -> int:
        """Choose by index, three times as often from `likely`, so most steps do something."""
        pool = likely * 3 + unlikely
        return pool[index % len(pool)]

    def pick_book(self, index: int) -> int:
        return self.pick(index, list(self.model_books), self.deleted_book_ids)

    def pick_borrower(self, index: int, likely: list[int] | None = None) -> int:
        live = sorted(self.model_borrower_ids)
        return self.pick(index, likely if likely else live, live + self.deleted_borrower_ids)

    def has_books_and_borrowers(self) -> bool:
        return bool(self.model_books or self.deleted_book_ids) and bool(
            self.model_borrower_ids or self.deleted_borrower_ids
        )

    # --- creating -----------------------------------------------------------------------------

    @initialize()
    def start_with_a_shelf(self) -> None:
        """Two borrowers and a title, so that lending is possible from the first step."""
        self.create_book(total_copies=2)
        self.create_borrower()
        self.create_borrower()

    @rule(total_copies=st.integers(min_value=1, max_value=4))
    def create_book(self, total_copies: int) -> None:
        response = self.book_client.create_book(book_payload(total_copies=total_copies))
        assert response.status_code == 201, response.text
        self.model_books[response.json()["id"]] = ModelBook(total_copies)

    @rule()
    def create_borrower(self) -> None:
        response = self.borrower_client.create_borrower(borrower_payload())
        assert response.status_code == 201, response.text
        self.model_borrower_ids.add(response.json()["id"])

    # --- lending ------------------------------------------------------------------------------

    @precondition(has_books_and_borrowers)
    @rule(book_index=INDEX, borrower_index=INDEX)
    def borrow(self, book_index: int, borrower_index: int) -> None:
        before = self.snapshot()
        book_id = self.pick_book(book_index)
        borrower_id = self.pick_borrower(borrower_index)
        book = self.model_books.get(book_id)
        if book is None or borrower_id not in self.model_borrower_ids:
            expected = 404
        elif borrower_id in book.borrower_ids or len(book.borrower_ids) >= book.total_copies:
            expected = 409
        else:
            expected = 200
            book.borrower_ids.add(borrower_id)

        response = self.book_client.borrow_book(book_id, borrower_id)

        self.check("borrow", response, expected, before)

    @precondition(has_books_and_borrowers)
    @rule(book_index=INDEX, borrower_index=INDEX)
    def give_back(self, book_index: int, borrower_index: int) -> None:
        before = self.snapshot()
        book_id = self.pick_book(book_index)
        book = self.model_books.get(book_id)
        holders = sorted(book.borrower_ids) if book else []
        borrower_id = self.pick_borrower(borrower_index, likely=holders)
        if book is None or borrower_id not in book.borrower_ids:
            expected = 404
        else:
            expected = 200
            book.borrower_ids.remove(borrower_id)

        response = self.book_client.return_book(book_id, borrower_id)

        self.check("give_back", response, expected, before)

    # --- changing and deleting ----------------------------------------------------------------

    @precondition(lambda self: bool(self.model_books or self.deleted_book_ids))
    @rule(book_index=INDEX, offset_from_loans=st.integers(min_value=-2, max_value=2))
    def resize_book(self, book_index: int, offset_from_loans: int) -> None:
        """Resize around the number of loans, where the boundary is.

        A title is sent along: when the resize is refused, the title must not change either.
        """
        before = self.snapshot()
        book_id = self.pick_book(book_index)
        book = self.model_books.get(book_id)
        on_loan = len(book.borrower_ids) if book else 0
        total_copies = max(1, on_loan + offset_from_loans)
        if book is None:
            expected = 404
        elif total_copies < on_loan:
            expected = 409
        else:
            expected = 200
            book.total_copies = total_copies

        response = self.book_client.update_book(
            book_id, {"title": "Renamed", "total_copies": total_copies}
        )

        self.check("resize_book", response, expected, before)

    @precondition(lambda self: len(self.model_books) >= 2)  # keep something to work on
    @rule(book_index=INDEX)
    def delete_book(self, book_index: int) -> None:
        before = self.snapshot()
        book_id = self.pick_book(book_index)
        book = self.model_books.get(book_id)
        if book is None:
            expected = 404
        elif book.borrower_ids:
            expected = 409
        else:
            expected = 204
            del self.model_books[book_id]
            self.deleted_book_ids.append(book_id)

        response = self.book_client.delete_book(book_id)

        self.check("delete_book", response, expected, before)

    @precondition(lambda self: len(self.model_borrower_ids) >= 2)
    @rule(borrower_index=INDEX)
    def delete_borrower(self, borrower_index: int) -> None:
        before = self.snapshot()
        borrower_id = self.pick_borrower(borrower_index)
        has_loans = any(borrower_id in book.borrower_ids for book in self.model_books.values())
        if borrower_id not in self.model_borrower_ids:
            expected = 404
        elif has_loans:
            expected = 409
        else:
            expected = 204
            self.model_borrower_ids.remove(borrower_id)
            self.deleted_borrower_ids.append(borrower_id)

        response = self.borrower_client.delete_borrower(borrower_id)

        self.check("delete_borrower", response, expected, before)

    # --- the invariants, checked after every step ---------------------------------------------

    @invariant()
    def books_match_the_model(self) -> None:
        books = self.book_client.list_books(**PAGE).json()
        assert {book["id"] for book in books} == set(self.model_books)
        for book in books:
            model = self.model_books[book["id"]]
            on_loan = len(model.borrower_ids)
            assert book["total_copies"] == model.total_copies
            assert book["available_copies"] == model.total_copies - on_loan
            assert 0 <= book["available_copies"] <= book["total_copies"]
            assert on_loan <= book["total_copies"]

    @invariant()
    def loans_match_the_model(self) -> None:
        borrowers = self.borrower_client.list_borrowers(**PAGE).json()
        assert {borrower["id"] for borrower in borrowers} == self.model_borrower_ids
        for borrower in borrowers:
            loans = self.borrower_client.list_loans(borrower["id"], **PAGE).json()
            active = [loan["book_id"] for loan in loans if loan["returned_at"] is None]
            expected = [
                book_id
                for book_id, book in self.model_books.items()
                if borrower["id"] in book.borrower_ids
            ]
            assert len(active) == len(set(active)), "a title is held twice by one borrower"
            assert sorted(active) == sorted(expected)

    @invariant()
    def available_list_matches_the_model(self) -> None:
        listed = {book["id"] for book in self.book_client.list_available_books(**PAGE).json()}
        expected = {
            book_id
            for book_id, book in self.model_books.items()
            if len(book.borrower_ids) < book.total_copies
        }
        assert listed == expected


TestLendingMachine = LendingMachine.TestCase
TestLendingMachine.settings = settings(
    max_examples=40,
    stateful_step_count=25,
    deadline=None,  # each step makes several HTTP calls; timing is not what is tested
    derandomize=True,  # the same sequences on every run, like the contract tests
)
