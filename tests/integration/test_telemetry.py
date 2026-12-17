"""
Telemetry: the `book.borrow` span and the `books.borrowed_total` counter the README promises.

Spans are recorded by an in-memory exporter attached to the active tracer provider. The counter
is built by the application's own `create_borrowed_counter` on a private meter provider with an
in-memory reader. Both are read back, so the names, the attributes and the values are checked,
not just that something was called.
"""

from dataclasses import dataclass
from unittest.mock import patch

import pytest
from opentelemetry import trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from app.main import create_app
from app.services import loan_service

COUNTER_NAME = "books.borrowed_total"


@dataclass
class Telemetry:
    spans: InMemorySpanExporter
    reader: InMemoryMetricReader

    def borrow_spans(self) -> list:
        return [span for span in self.spans.get_finished_spans() if span.name == "book.borrow"]

    def counter(self):
        """The counter's metric as recorded so far, or None if nothing was counted yet."""
        data = self.reader.get_metrics_data()
        for resource in data.resource_metrics if data else []:
            for scope in resource.scope_metrics:
                for metric in scope.metrics:
                    if metric.name == COUNTER_NAME:
                        return metric
        return None

    def borrowed_total(self, **attributes: str) -> int:
        """The count for one set of attributes, recorded during this test."""
        metric = self.counter()
        if metric is None:
            return 0
        return sum(p.value for p in metric.data.data_points if dict(p.attributes) == attributes)


def _active_sdk_tracer_provider() -> TracerProvider:
    """The SDK tracer provider in use, installing one if none is set yet.

    OpenTelemetry allows a global provider to be set only once per process, and pytest may run
    more than once in one process (mutmut does). So attach to the provider that is already
    there instead of assuming this test installs the first one.
    """
    if not isinstance(trace.get_tracer_provider(), TracerProvider):
        trace.set_tracer_provider(TracerProvider())
    provider = trace.get_tracer_provider()
    assert isinstance(provider, TracerProvider), f"not an SDK provider: {provider!r}"
    return provider


@pytest.fixture
def telemetry(monkeypatch) -> Telemetry:
    spans = InMemorySpanExporter()
    processor = SimpleSpanProcessor(spans)
    _active_sdk_tracer_provider().add_span_processor(processor)

    # A meter provider cannot take a new reader after it is created, so record the counter on a
    # private provider instead. It is built by the application's own `create_borrowed_counter`,
    # so its name, description and unit are what the tests check.
    reader = InMemoryMetricReader()
    meter = MeterProvider(metric_readers=[reader]).get_meter(loan_service.__name__)
    monkeypatch.setattr(
        loan_service, "books_borrowed_counter", loan_service.create_borrowed_counter(meter)
    )

    yield Telemetry(spans, reader)

    processor.shutdown()  # stop recording; the provider itself belongs to the process


def test_borrow_records_a_span_describing_the_loan(
    telemetry, book_client, make_book, make_borrower
):
    book, borrower = make_book(), make_borrower()

    assert book_client.borrow_book(book["id"], borrower["id"]).status_code == 200

    [span] = telemetry.borrow_spans()
    assert dict(span.attributes) == {
        "book.id": book["id"],
        "borrower.id": borrower["id"],
        "book.title": book["title"],
    }
    assert span.status.status_code is not StatusCode.ERROR


def test_borrow_increments_the_counter_by_one_per_loan(
    telemetry, book_client, make_book, make_borrower
):
    book, borrower = make_book(total_copies=2), make_borrower()
    attributes = {"book.id": str(book["id"]), "borrower.id": str(borrower["id"])}

    book_client.borrow_book(book["id"], borrower["id"])

    assert telemetry.borrowed_total(**attributes) == 1


def test_the_counter_is_a_monotonic_sum_with_the_documented_name_unit_and_description(
    telemetry, book_client, make_book, make_borrower, lend
):
    lend(make_book(), make_borrower())

    metric = telemetry.counter()

    assert metric is not None, f"no metric named {COUNTER_NAME} was recorded"
    assert metric.unit == "1"
    assert metric.description == "Total number of successful book borrow operations"
    assert metric.data.is_monotonic is True


def test_failed_borrow_marks_the_span_as_error_and_is_not_counted(
    telemetry, book_client, make_borrower
):
    borrower = make_borrower()

    assert book_client.borrow_book(9999, borrower["id"]).status_code == 404

    [span] = telemetry.borrow_spans()
    assert span.status.status_code is StatusCode.ERROR
    assert span.status.description.startswith("BookNotFoundError")
    assert [event.name for event in span.events] == ["exception"]
    assert dict(span.attributes) == {"book.id": 9999, "borrower.id": borrower["id"]}
    assert telemetry.counter() is None  # nothing was counted


def test_telemetry_is_flushed_when_the_application_shuts_down(client):
    flushed = []
    client.app.state.shutdown_telemetry = lambda: flushed.append(True)

    assert flushed == []

    client.__exit__(None, None, None)

    assert flushed == [True]


def test_create_app_configures_telemetry_by_default_and_keeps_its_shutdown_function():
    # configure_otel is patched: the real one starts background threads (see the steering notes).
    flush = object()
    with patch("app.main.configure_otel", return_value=flush) as configure_otel:
        app = create_app()

    configure_otel.assert_called_once_with()
    assert app.state.shutdown_telemetry is flush


def test_create_app_without_telemetry_does_not_configure_it():
    with patch("app.main.configure_otel") as configure_otel:
        app = create_app(configure_telemetry=False)

    configure_otel.assert_not_called()
    assert app.state.shutdown_telemetry() is None
