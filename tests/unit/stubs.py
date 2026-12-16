"""
Helpers that configure the mocked database session in unit tests.

Kept apart from conftest.py, which holds pytest fixtures only, and from
factories.py, which builds model objects.
"""

from unittest.mock import MagicMock

from app.models.book import Book


def stub_lookups(mock_db, book=None, borrower=None):
    """Make db.query(Book|Borrower).filter().first() return the given entities."""

    def query_side_effect(model):
        q = MagicMock()
        q.filter.return_value.first.return_value = book if model is Book else borrower
        return q

    mock_db.query.side_effect = query_side_effect


def stub_update_rowcount(mock_db, rowcount):
    """Set how many rows the next UPDATE and DELETE statements report as changed."""
    mock_db.execute.return_value.rowcount = rowcount
