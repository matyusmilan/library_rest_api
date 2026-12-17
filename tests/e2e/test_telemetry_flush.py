"""Telemetry that is still buffered when the server stops must reach the exporters.

The console exporter writes to the server's stdout, which the `Server` helper keeps in a log
file. The metric reader exports every 15 seconds and the span processor in batches, so within a
short test only a flush on shutdown can put a borrow in the log.
"""


def test_a_borrow_span_is_flushed_on_shutdown(server, book_client, make_book, make_borrower, lend):
    lend(make_book(), make_borrower())

    server.stop()

    assert '"name": "book.borrow"' in server.log


def test_the_borrow_metric_is_flushed_on_shutdown(
    server, book_client, make_book, make_borrower, lend
):
    lend(make_book(), make_borrower())

    server.stop()

    assert "books.borrowed_total" in server.log
