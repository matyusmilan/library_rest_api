"""The OpenAPI response objects that document problem documents."""

from app.schemas.problem import (
    PROBLEM_MEDIA_TYPE,
    ProblemDetails,
    problem_response,
)


def test_problem_response_has_the_description_and_the_problem_schema():
    response = problem_response("Something is wrong")
    assert response == {
        "description": "Something is wrong",
        "content": {PROBLEM_MEDIA_TYPE: {"schema": ProblemDetails.model_json_schema()}},
    }
