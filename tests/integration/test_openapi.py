"""
The OpenAPI document is part of the contract: it names the service, carries its version and
lists exactly the endpoints the README promises.
"""

import tomllib
from pathlib import Path

HTTP_METHODS = {"get", "post", "put", "patch", "delete"}

EXPECTED_OPERATIONS = {
    ("GET", "/books/"),
    ("POST", "/books/"),
    ("GET", "/books/available"),
    ("GET", "/books/{book_id}"),
    ("PATCH", "/books/{book_id}"),
    ("DELETE", "/books/{book_id}"),
    ("POST", "/books/{book_id}/borrow"),
    ("POST", "/books/{book_id}/return"),
    ("GET", "/borrowers/"),
    ("POST", "/borrowers/"),
    ("GET", "/borrowers/{borrower_id}"),
    ("PATCH", "/borrowers/{borrower_id}"),
    ("DELETE", "/borrowers/{borrower_id}"),
    ("GET", "/borrowers/{borrower_id}/books"),
    ("GET", "/borrowers/{borrower_id}/loans"),
    ("GET", "/health/live"),
    ("GET", "/health/ready"),
}


def _openapi(client) -> dict:
    return client.get("/openapi.json").json()


def _project_version() -> str:
    # Search upwards: the tests may run from a copy of the project (mutation testing does).
    for folder in Path(__file__).resolve().parents:
        candidate = folder / "pyproject.toml"
        if candidate.exists():
            return tomllib.loads(candidate.read_text())["project"]["version"]
    raise FileNotFoundError("pyproject.toml not found above the tests")


def test_openapi_lists_exactly_the_documented_endpoints(client):
    paths = _openapi(client)["paths"]

    operations = {
        (method.upper(), path)
        for path, item in paths.items()
        for method in item
        if method in HTTP_METHODS
    }

    assert operations == EXPECTED_OPERATIONS


def test_openapi_info_names_the_service(client):
    info = _openapi(client)["info"]

    assert info["title"] == "Library Management System"
    assert info["description"] == "A RESTful API for managing a library's books and borrowers."


def test_openapi_version_matches_the_project_version(client):
    assert _openapi(client)["info"]["version"] == _project_version()
