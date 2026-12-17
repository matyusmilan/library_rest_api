"""Thin API clients: one class per resource, one method per endpoint.

Each method sends a request and returns the raw response. Asserting on it is the test's job,
so a test about a 409 can still look at the status and the body. The URLs live only here.

The wrapped client is any `httpx2.Client`: the in-process `TestClient` today, and a client
pointed at a real server later. It stays reachable as `.http` for wire-level tests that must
send requests the clients cannot, such as malformed JSON or a missing `Content-Type`.
"""

from httpx2 import Client, Response


class BookClient:
    """The /books endpoints."""

    def __init__(self, http: Client) -> None:
        self.http = http

    def create_book(self, payload: dict) -> Response:
        return self.http.post("/books/", json=payload)

    def get_book(self, book_id: int) -> Response:
        return self.http.get(f"/books/{book_id}")

    def list_books(self, **params: object) -> Response:
        return self.http.get("/books/", params=params)

    def list_available_books(self, **params: object) -> Response:
        return self.http.get("/books/available", params=params)

    def update_book(self, book_id: int, changes: dict) -> Response:
        return self.http.patch(f"/books/{book_id}", json=changes)

    def delete_book(self, book_id: int) -> Response:
        return self.http.delete(f"/books/{book_id}")

    def borrow_book(self, book_id: int, borrower_id: object) -> Response:
        return self.http.post(f"/books/{book_id}/borrow", json={"borrower_id": borrower_id})

    def return_book(self, book_id: int, borrower_id: object) -> Response:
        return self.http.post(f"/books/{book_id}/return", json={"borrower_id": borrower_id})


class BorrowerClient:
    """The /borrowers endpoints."""

    def __init__(self, http: Client) -> None:
        self.http = http

    def create_borrower(self, payload: dict) -> Response:
        return self.http.post("/borrowers/", json=payload)

    def get_borrower(self, borrower_id: int) -> Response:
        return self.http.get(f"/borrowers/{borrower_id}")

    def list_borrowers(self, **params: object) -> Response:
        return self.http.get("/borrowers/", params=params)

    def update_borrower(self, borrower_id: int, changes: dict) -> Response:
        return self.http.patch(f"/borrowers/{borrower_id}", json=changes)

    def delete_borrower(self, borrower_id: int) -> Response:
        return self.http.delete(f"/borrowers/{borrower_id}")

    def list_borrowed_books(self, borrower_id: int) -> Response:
        return self.http.get(f"/borrowers/{borrower_id}/books")

    def list_loans(self, borrower_id: int, **params: object) -> Response:
        return self.http.get(f"/borrowers/{borrower_id}/loans", params=params)


class HealthClient:
    """The /health endpoints."""

    def __init__(self, http: Client) -> None:
        self.http = http

    def check_liveness(self) -> Response:
        return self.http.get("/health/live")

    def check_readiness(self) -> Response:
        return self.http.get("/health/ready")
