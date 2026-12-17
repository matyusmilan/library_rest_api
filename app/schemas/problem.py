from typing import Any

from pydantic import BaseModel, Field

PROBLEM_MEDIA_TYPE = "application/problem+json"


class ProblemDetails(BaseModel):
    """RFC 9457 problem document, returned for every error."""

    type: str = Field(examples=["urn:library:problem:book-not-found"])
    title: str = Field(examples=["Book not found"])
    status: int = Field(examples=[404])
    detail: str = Field(examples=["Book with id 9999 not found."])
    instance: str = Field(description="The request path.", examples=["/books/9999"])


class ValidationProblemDetails(ProblemDetails):
    errors: list[dict[str, Any]] = Field(
        description="One entry per problem, each with `loc`, `msg` and `type`."
    )


# Replaces FastAPI's default 422 documentation, whose `detail` list no longer matches.
VALIDATION_PROBLEM_RESPONSE = {
    "description": "Validation problem",
    "content": {PROBLEM_MEDIA_TYPE: {"schema": ValidationProblemDetails.model_json_schema()}},
}


def problem_response(description: str) -> dict[str, Any]:
    return {
        "description": description,
        "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
    }


BAD_REQUEST_PROBLEM_RESPONSE = problem_response("The request body could not be parsed")
NOT_FOUND_PROBLEM_RESPONSE = problem_response("The book, borrower or loan does not exist")
CONFLICT_PROBLEM_RESPONSE = problem_response("The request conflicts with the current state")
UNAVAILABLE_PROBLEM_RESPONSE = problem_response("The database is unreachable")
