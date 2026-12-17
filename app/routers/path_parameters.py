from typing import Annotated

from fastapi import Path

from app.schemas.identifiers import MAX_SAFE_INTEGER

BookId = Annotated[int, Path(gt=0, le=MAX_SAFE_INTEGER)]
BorrowerId = Annotated[int, Path(gt=0, le=MAX_SAFE_INTEGER)]
