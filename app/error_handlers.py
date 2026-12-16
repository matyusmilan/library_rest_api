import re
from http import HTTPStatus

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.exceptions import ConflictError, DomainError, NotFoundError
from app.schemas.problem import PROBLEM_MEDIA_TYPE

PROBLEM_TYPE_PREFIX = "urn:library:problem:"

_CAPITALISED_WORD = re.compile(r"[A-Z][a-z0-9]*")
# Class names write acronyms as plain words (DuplicateIsbnError); restore them in titles.
_ACRONYMS = {"isbn": "ISBN"}


def _problem(
    request: Request,
    status_code: int,
    title: str,
    detail: str,
    *,
    problem_type: str = "about:blank",
    headers: dict[str, str] | None = None,
    **extensions: object,
) -> JSONResponse:
    """Build an RFC 9457 problem document."""
    body = {
        "type": problem_type,
        "title": title,
        "status": status_code,
        "detail": detail,
        "instance": request.url.path,
        **extensions,
    }
    return JSONResponse(
        body, status_code=status_code, media_type=PROBLEM_MEDIA_TYPE, headers=headers
    )


def _title(words: list[str]) -> str:
    title = " ".join(words).capitalize()
    for lower, upper in _ACRONYMS.items():
        title = title.replace(lower, upper)
    return title


def _domain_problem(request: Request, exc: DomainError, status_code: int) -> JSONResponse:
    # BookNotFoundError -> type "urn:library:problem:book-not-found", title "Book not found".
    # Deriving both from the class name means a new exception needs no change here.
    words = _CAPITALISED_WORD.findall(type(exc).__name__.removesuffix("Error"))
    return _problem(
        request,
        status_code,
        title=_title(words),
        detail=str(exc),
        problem_type=PROBLEM_TYPE_PREFIX + "-".join(words).lower(),
    )


def _status_phrase(status_code: int) -> str:
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return "Error"


def register_error_handlers(app: FastAPI) -> None:
    """Make every error response an RFC 9457 problem document."""

    @app.exception_handler(NotFoundError)
    async def handle_not_found(request: Request, exc: NotFoundError) -> JSONResponse:
        return _domain_problem(request, exc, status.HTTP_404_NOT_FOUND)

    @app.exception_handler(ConflictError)
    async def handle_conflict(request: Request, exc: ConflictError) -> JSONResponse:
        return _domain_problem(request, exc, status.HTTP_409_CONFLICT)

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Only where, what and which rule; the rejected input is not echoed back.
        errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return _problem(
            request,
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            title="Request validation failed",
            detail="The request is invalid. See `errors` for each problem.",
            problem_type=PROBLEM_TYPE_PREFIX + "validation-error",
            errors=errors,
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _problem(
            request,
            exc.status_code,
            title=_status_phrase(exc.status_code),
            detail=str(exc.detail),
            headers=exc.headers,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception) -> JSONResponse:
        # The exception is still logged by the server; the client gets no internals.
        return _problem(
            request,
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            title=_status_phrase(status.HTTP_500_INTERNAL_SERVER_ERROR),
            detail="An unexpected error occurred.",
        )
