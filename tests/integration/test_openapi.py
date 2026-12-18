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


PROBLEM_JSON = "application/problem+json"
DOCUMENTED_ERRORS = {
    ("GET", "/books/{book_id}"): {"404"},
    ("POST", "/books/"): {"409"},
    ("PATCH", "/books/{book_id}"): {"404", "409"},
    ("DELETE", "/books/{book_id}"): {"404", "409"},
    ("POST", "/books/{book_id}/borrow"): {"404", "409"},
    ("POST", "/books/{book_id}/return"): {"404"},
    ("POST", "/borrowers/"): {"409"},
    ("GET", "/borrowers/{borrower_id}"): {"404"},
    ("PATCH", "/borrowers/{borrower_id}"): {"404", "409"},
    ("DELETE", "/borrowers/{borrower_id}"): {"404", "409"},
    ("GET", "/borrowers/{borrower_id}/books"): {"404"},
    ("GET", "/borrowers/{borrower_id}/loans"): {"404"},
}


def test_openapi_documents_the_business_errors_of_each_endpoint(client):
    paths = _openapi(client)["paths"]
    for (method, path), codes in DOCUMENTED_ERRORS.items():
        assert codes <= set(paths[path][method.lower()]["responses"]), (method, path)


def test_openapi_documents_every_error_as_a_problem_document(client):
    paths = _openapi(client)["paths"]
    for path, item in paths.items():
        for method, operation in item.items():
            for code, response in operation["responses"].items():
                if code.startswith(("4", "5")):
                    assert list(response["content"]) == [PROBLEM_JSON], (method, path, code)


def test_openapi_documents_a_patch_body_as_non_null_with_at_least_one_field(client):
    schema = _openapi(client)["components"]["schemas"]["BookUpdate"]
    assert schema["minProperties"] == 1
    assert schema["additionalProperties"] is False
    assert all(
        "anyOf" not in prop and "default" not in prop for prop in schema["properties"].values()
    )


def test_openapi_documents_the_isbn_pattern(client):
    isbn = _openapi(client)["components"]["schemas"]["BookCreate"]["properties"]["isbn"]
    assert "pattern" in isbn


def test_openapi_documents_the_email_form_the_api_enforces(client):
    schemas = _openapi(client)["components"]["schemas"]
    create = schemas["BorrowerCreate"]["properties"]["email"]
    update = schemas["BorrowerUpdate"]["properties"]["email"]

    assert create["pattern"] == update["pattern"]
    assert create["pattern"].startswith("^") and create["pattern"].endswith("$")
    assert create["maxLength"] == update["maxLength"] == 254
    # `format: email` would promise more than the pattern says (and Schemathesis checks it).
    assert "format" not in create and "format" not in update


def test_openapi_documents_the_unparsable_body_and_validation_errors_on_every_endpoint(client):
    paths = _openapi(client)["paths"]
    for path, item in paths.items():
        for method, operation in item.items():
            assert {"400", "422"} <= set(operation["responses"]), (method, path)
