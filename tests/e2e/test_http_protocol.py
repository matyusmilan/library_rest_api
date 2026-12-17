"""What goes over the wire: redirects, headers and error documents of a real server.

The in-process TestClient follows redirects silently and never opens a socket, so these
facts are only visible against a real server.
"""

from tests.support.builders import book_payload
from tests.support.problems import PROBLEM_JSON, assert_problem


def test_collection_url_without_trailing_slash_redirects_with_307(client):
    response = client.get("/books")

    assert response.status_code == 307
    assert response.headers["location"].endswith("/books/")


def test_create_book_returns_201_with_a_relative_location_header(book_client):
    response = book_client.create_book(book_payload())

    assert response.status_code == 201
    assert response.headers["location"] == f"/books/{response.json()['id']}"


def test_unknown_route_is_a_problem_document(client):
    response = client.get("/no-such-route")

    body = assert_problem(response, 404)
    assert body["type"] == "about:blank"
    assert body["instance"] == "/no-such-route"


def test_wrong_method_is_a_405_problem_document_with_an_allow_header(client):
    response = client.delete("/books/")

    assert_problem(response, 405)
    assert "GET" in response.headers["allow"]


def test_domain_error_travels_as_problem_json(book_client):
    response = book_client.get_book(999999)

    assert response.headers["content-type"] == PROBLEM_JSON
    assert_problem(response, 404, "book-not-found")
