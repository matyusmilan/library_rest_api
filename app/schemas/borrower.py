from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field

from app.schemas.patch import PartialUpdate

# The accepted e-mail form, as one pattern that the API enforces and OpenAPI documents. It has no
# lookahead on purpose: a lookahead cannot be generated from (Schemathesis, Hypothesis) and the
# Rust regex engine of pydantic does not support it. ASCII only: letters, digits and `_ % + -` in
# the local part, dots only between parts, a domain of dot-separated labels with a letter TLD.
EMAIL_PATTERN = (
    r"^[A-Za-z0-9_%+-]+(?:\.[A-Za-z0-9_%+-]+)*"
    r"@(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$"
)


def _lowercase_domain(email: str) -> str:
    """Domains are case-insensitive, so `a@X.com` and `a@x.com` must be one address."""
    # The pattern allows exactly one "@", so partition and rpartition are the same here.
    local_part, _, domain = email.rpartition("@")  # pragma: no mutate
    return f"{local_part}@{domain.lower()}"


# Field rules shared by BorrowerCreate and BorrowerUpdate.
Name = Annotated[str, Field(min_length=1, max_length=255)]
Email = Annotated[
    str,
    Field(pattern=EMAIL_PATTERN, max_length=254),
    AfterValidator(_lowercase_domain),
]


class BorrowerCreate(BaseModel):
    """Request body for registering a new borrower."""

    name: Name = Field(..., examples=["Alice Smith"])
    email: Email = Field(..., examples=["alice@example.com"])


class BorrowerUpdate(PartialUpdate):
    """Request body for changing a borrower. Send only the fields to change."""

    name: Name | None = None
    email: Email | None = None


class BorrowerResponse(BaseModel):
    """Response body representing a borrower."""

    id: int
    name: str
    email: str

    model_config = {"from_attributes": True}
