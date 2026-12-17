from dataclasses import dataclass

from fastapi import Query

from app.schemas.identifiers import MAX_SAFE_INTEGER


@dataclass
class Pagination:
    limit: int
    offset: int


def pagination(
    limit: int = Query(50, ge=1, le=100, description="Maximum number of items to return"),
    offset: int = Query(0, ge=0, le=MAX_SAFE_INTEGER, description="Number of items to skip"),
) -> Pagination:
    """Shared `limit` / `offset` query parameters for list endpoints."""
    return Pagination(limit=limit, offset=offset)
