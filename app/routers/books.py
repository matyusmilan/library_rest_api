from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.routers.links import BOOK_BORROWED_LINKS, BOOK_CREATED_LINKS
from app.routers.pagination import Pagination, pagination
from app.routers.path_parameters import BookId
from app.schemas.book import BookCreate, BookResponse, BookUpdate, LoanRequest
from app.schemas.problem import CONFLICT_PROBLEM_RESPONSE, NOT_FOUND_PROBLEM_RESPONSE
from app.services import book_service, loan_service

router = APIRouter(prefix="/books", tags=["books"])


@router.get("/", response_model=list[BookResponse], summary="List all books")
def list_books(
    page: Pagination = Depends(pagination), db: Session = Depends(get_db)
) -> list[BookResponse]:
    """Return every book in the library, whether or not a copy is available."""
    return book_service.list_books(db, page.limit, page.offset)


# `/available` must be declared before `/{book_id}`, otherwise the path
# parameter captures it and the request fails with 422.
@router.get(
    "/available",
    response_model=list[BookResponse],
    summary="List books that can be borrowed",
)
def list_available_books(
    page: Pagination = Depends(pagination), db: Session = Depends(get_db)
) -> list[BookResponse]:
    """Return the books that have at least one copy available to borrow."""
    return book_service.list_available_books(db, page.limit, page.offset)


@router.api_route("/available", methods=["PATCH", "DELETE"], include_in_schema=False)
def reject_available_write() -> None:
    # Without this route `PATCH /books/available` reaches `/{book_id}` and answers 422.
    raise HTTPException(
        status.HTTP_405_METHOD_NOT_ALLOWED, "Method Not Allowed", headers={"Allow": "GET"}
    )


@router.get(
    "/{book_id}",
    response_model=BookResponse,
    summary="Get a book by ID",
    responses={404: NOT_FOUND_PROBLEM_RESPONSE},
)
def get_book(book_id: BookId, db: Session = Depends(get_db)) -> BookResponse:
    """Return a single book. Returns 404 if it does not exist."""
    return book_service.get_book(db, book_id)


@router.post(
    "/",
    response_model=BookResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add a new book",
    responses={201: {"links": BOOK_CREATED_LINKS}, 409: CONFLICT_PROBLEM_RESPONSE},
)
def create_book(
    data: BookCreate, request: Request, response: Response, db: Session = Depends(get_db)
) -> BookResponse:
    """Add a new book to the library. Returns 409 if the ISBN already exists.

    The `Location` header points to the new book.
    """
    book = book_service.create_book(db, data)
    response.headers["Location"] = str(request.app.url_path_for("get_book", book_id=book.id))
    return book


@router.patch(
    "/{book_id}",
    response_model=BookResponse,
    summary="Update a book",
    responses={404: NOT_FOUND_PROBLEM_RESPONSE, 409: CONFLICT_PROBLEM_RESPONSE},
)
def update_book(book_id: BookId, data: BookUpdate, db: Session = Depends(get_db)) -> BookResponse:
    """Change the fields that are sent; the others stay as they are.

    Returns 404 if the book does not exist. Returns 409 if the ISBN belongs to another
    book, or if `total_copies` would drop below the number of copies currently on loan.
    """
    return book_service.update_book(db, book_id, data)


@router.delete(
    "/{book_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a book",
    responses={404: NOT_FOUND_PROBLEM_RESPONSE, 409: CONFLICT_PROBLEM_RESPONSE},
)
def delete_book(book_id: BookId, db: Session = Depends(get_db)) -> None:
    """Delete a book together with its returned-loan history.

    Returns 404 if the book does not exist, and 409 while any copy is on loan.
    """
    book_service.delete_book(db, book_id)


@router.post(
    "/{book_id}/borrow",
    response_model=BookResponse,
    summary="Borrow a book",
    responses={
        200: {"links": BOOK_BORROWED_LINKS},
        404: NOT_FOUND_PROBLEM_RESPONSE,
        409: CONFLICT_PROBLEM_RESPONSE,
    },
)
def borrow_book(book_id: BookId, body: LoanRequest, db: Session = Depends(get_db)) -> BookResponse:
    """
    Lend one copy of the book to the borrower.

    Returns 404 if the book or borrower does not exist. Returns 409 if no copy is
    available, or if the borrower already holds a copy of this book.
    """
    return loan_service.borrow_book(db, book_id, body.borrower_id)


@router.post(
    "/{book_id}/return",
    response_model=BookResponse,
    summary="Return a borrowed book",
    responses={404: NOT_FOUND_PROBLEM_RESPONSE},
)
def return_book(book_id: BookId, body: LoanRequest, db: Session = Depends(get_db)) -> BookResponse:
    """
    Take back the borrower's copy and make it available again.

    Returns 404 if the book, the borrower or the borrower's active loan does not exist.
    """
    return loan_service.return_book(db, book_id, body.borrower_id)
