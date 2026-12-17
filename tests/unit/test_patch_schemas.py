"""Unit tests for PATCH request bodies: what counts as a valid partial update."""

import pytest
from pydantic import ValidationError

from app.schemas.book import BookUpdate
from app.schemas.borrower import BorrowerUpdate


def test_book_update_accepts_a_single_field():
    update = BookUpdate(title="New title")

    assert update.model_fields_set == {"title"}
    assert update.model_dump(exclude_unset=True) == {"title": "New title"}


def test_book_update_rejects_an_empty_body():
    with pytest.raises(ValidationError, match="At least one field"):
        BookUpdate()


@pytest.mark.parametrize("field", ["title", "author", "isbn", "total_copies"])
def test_book_update_rejects_a_null_field(field):
    with pytest.raises(ValidationError, match="cannot be null"):
        BookUpdate(**{field: None})


@pytest.mark.parametrize(
    "body",
    [{"isbn": "notanisbn"}, {"total_copies": 0}, {"total_copies": 1001}, {"title": ""}],
)
def test_book_update_applies_the_same_field_rules_as_create(body):
    with pytest.raises(ValidationError):
        BookUpdate(**body)


def test_borrower_update_rejects_an_empty_body():
    with pytest.raises(ValidationError, match="At least one field"):
        BorrowerUpdate()


@pytest.mark.parametrize("field", ["name", "email"])
def test_borrower_update_rejects_a_null_field(field):
    with pytest.raises(ValidationError, match="cannot be null"):
        BorrowerUpdate(**{field: None})


@pytest.mark.parametrize("body", [{"name": ""}, {"name": "x" * 256}, {"email": "not-an-email"}])
def test_borrower_update_applies_the_same_field_rules_as_create(body):
    with pytest.raises(ValidationError):
        BorrowerUpdate(**body)


def test_book_update_json_schema_documents_non_null_fields_without_defaults():
    schema = BookUpdate.model_json_schema()
    assert schema["minProperties"] == 1
    assert schema["properties"]["title"] == {
        "type": "string",
        "minLength": 1,
        "maxLength": 255,
        "title": "Title",
    }
    assert schema["properties"]["total_copies"]["type"] == "integer"


def test_borrower_update_json_schema_documents_non_null_fields_without_defaults():
    properties = BorrowerUpdate.model_json_schema()["properties"]
    assert all("anyOf" not in prop and "default" not in prop for prop in properties.values())
    assert properties["name"]["type"] == "string"
