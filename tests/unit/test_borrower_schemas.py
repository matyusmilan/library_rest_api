"""
Unit tests for the e-mail rule of the borrower bodies.

The same pattern is enforced by the API and documented in OpenAPI, so these tests check that the
two cannot drift apart: whatever the pattern generates must be accepted.
"""

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from app.schemas.borrower import EMAIL_PATTERN, BorrowerCreate, BorrowerUpdate


def _create(email: str) -> BorrowerCreate:
    return BorrowerCreate(name="Alice", email=email)


@pytest.mark.parametrize(
    "email",
    [
        pytest.param("alice@example.com", id="plain"),
        pytest.param("first.last@example.com", id="dot-in-local-part"),
        pytest.param("a+tag_x%y-z@sub.example.org", id="allowed-local-characters"),
        pytest.param("0@0.test", id="test-tld-found-by-schemathesis"),
        pytest.param("a@localhost.invalid", id="reserved-tld"),
        pytest.param("a@x-y.example.io", id="hyphen-inside-a-label"),
        pytest.param("a@" + "b" * 63 + ".com", id="label-of-63-characters"),
    ],
)
def test_email_in_the_documented_form_is_accepted(email):
    assert _create(email).email == email


@pytest.mark.parametrize(
    "email",
    [
        pytest.param("notanemail", id="no-at-sign"),
        pytest.param("bob@", id="missing-domain"),
        pytest.param("@example.com", id="missing-local-part"),
        pytest.param("a@b", id="no-dot-in-domain"),
        pytest.param("a@b.c", id="one-letter-tld"),
        pytest.param("a@b.c1", id="tld-with-a-digit"),
        pytest.param("a@b.123", id="numeric-tld"),
        pytest.param("a b@example.com", id="space-in-local-part"),
        pytest.param(".a@example.com", id="leading-dot"),
        pytest.param("a.@example.com", id="trailing-dot"),
        pytest.param("a..b@example.com", id="double-dot"),
        pytest.param("a@-b.com", id="label-starts-with-hyphen"),
        pytest.param("a@b-.com", id="label-ends-with-hyphen"),
        pytest.param("a@b..com", id="empty-label"),
        pytest.param("a@" + "b" * 64 + ".com", id="label-of-64-characters"),
        pytest.param("a@@example.com", id="two-at-signs"),
        pytest.param("\u00e9@example.com", id="non-ascii-local-part"),
        pytest.param("a@exa\u00e9mple.com", id="non-ascii-domain"),
        pytest.param("a@example.com\n", id="trailing-newline"),
        pytest.param("a" * 243 + "@example.com", id="255-characters"),
    ],
)
def test_email_outside_the_documented_form_is_rejected(email):
    with pytest.raises(ValidationError):
        _create(email)


def test_email_of_254_characters_is_accepted():
    email = "a" * 242 + "@example.com"
    assert len(email) == 254

    assert _create(email).email == email


def test_domain_is_lower_cased_and_local_part_keeps_its_case():
    assert _create("Alice.Smith@EXAMPLE.Com").email == "Alice.Smith@example.com"


def test_update_lower_cases_the_domain_too():
    update = BorrowerUpdate(email="Alice@EXAMPLE.com")

    assert update.email == "Alice@example.com"


def test_update_rejects_an_email_outside_the_documented_form():
    with pytest.raises(ValidationError):
        BorrowerUpdate(email="a@b.c")


@settings(max_examples=300, deadline=None, suppress_health_check=list(HealthCheck))
@given(st.from_regex(EMAIL_PATTERN, fullmatch=True).filter(lambda value: len(value) <= 254))
def test_every_address_the_pattern_describes_is_accepted(email):
    accepted = _create(email).email

    assert accepted.lower() == email.lower()
