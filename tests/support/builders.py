"""Request payload builders that hand out unique, valid data.

The API requires a unique ISBN per book and a unique e-mail per borrower. Builders draw them
from a counter, so a test never has to number its own data, and any field can be overridden:
`book_payload(total_copies=3)`, `book_payload(isbn="not-an-isbn")`.
"""

from itertools import count

_sequence = count(1)


def isbn13(n: int) -> str:
    """A well-formed ISBN-13 (978 prefix, correct check digit) that is unique for each `n`."""
    body = f"978{n:09d}"
    weighted = sum(int(digit) * (1 if i % 2 == 0 else 3) for i, digit in enumerate(body))
    return body + str((10 - weighted % 10) % 10)


def next_isbn() -> str:
    return isbn13(next(_sequence))


def next_email() -> str:
    return f"user{next(_sequence)}@example.com"


def book_payload(**overrides: object) -> dict:
    """A valid new book. `total_copies` is left out so the API default applies."""
    payload = {"title": "Clean Code", "author": "Robert C. Martin", "isbn": next_isbn()}
    return {**payload, **overrides}


def borrower_payload(**overrides: object) -> dict:
    payload = {"name": "Alice Smith", "email": next_email()}
    return {**payload, **overrides}
