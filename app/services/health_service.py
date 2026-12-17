from sqlalchemy import text
from sqlalchemy.orm import Session


def check_database(db: Session) -> None:
    """Raise a SQLAlchemyError if the database does not answer a trivial query."""
    db.execute(text("SELECT 1"))
