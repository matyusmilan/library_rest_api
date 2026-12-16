"""Assertions for RFC 9457 problem documents."""

from httpx2 import Response

PROBLEM_JSON = "application/problem+json"
TYPE_PREFIX = "urn:library:problem:"


def assert_problem(response: Response, status: int, problem_type: str | None = None) -> dict:
    """Check the status, the content type and, if given, the `type`; return the body.

    `problem_type` is the part after `urn:library:problem:`, for example "book-not-found".
    """
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == PROBLEM_JSON
    body = response.json()
    assert body["status"] == status
    if problem_type is not None:
        assert body["type"] == TYPE_PREFIX + problem_type
    return body
