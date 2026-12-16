from datetime import datetime

from pydantic import BaseModel


class LoanResponse(BaseModel):
    """One loan of a book copy. It is active while `returned_at` is null."""

    id: int
    book_id: int
    borrower_id: int
    borrowed_at: datetime
    returned_at: datetime | None

    model_config = {"from_attributes": True}
