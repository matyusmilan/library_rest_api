"""
Telemetry: the `book.borrow` span and the `books.borrowed_total` counter the README promises.

The application creates its tracer and counter when the module is imported, and they become
real the moment a provider is installed, exactly as in production (see `configure_otel`).
These tests install in-memory providers once for the whole run and read back what was recorded,
so the names, the attributes and the values are checked, not just that something was called.
"""

from dataclasses import dataclass

import pytest
from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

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
        """The count for one set of attributes. It is cumulative over the whole test run."""
        metric = self.counter()
        if metric is None:
            return 0
        return sum(p.value for p in metric.data.data_points if dict(p.attributes) == attributes)


@pytest.fixture(scope="session")
def _recorders():
    spans = InMemorySpanExporter()
    tracer_provider = TracerProvider()
    tracer_provider.add_span_processor(SimpleSpanProcessor(spans))
    reader = InMemoryMetricReader()
    meter_provider = MeterProvider(metric_readers=[reader])

    trace.set_tracer_provider(tracer_provider)
    metrics.set_meter_provider(meter_provider)
    # OpenTelemetry ignores a second provider; fail loudly instead of reading an empty recorder.
    assert trace.get_tracer_provider() is tracer_provider, "a provider was installed earlier"
    return spans, reader


@pytest.fixture
def telemetry(_recorders) -> Telemetry:
    spans, reader = _recorders
    spans.clear()
    return Telemetry(spans, reader)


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
    before = telemetry.borrowed_total(**attributes)

    book_client.borrow_book(book["id"], borrower["id"])

    assert telemetry.borrowed_total(**attributes) == before + 1


def test_the_counter_is_a_monotonic_sum_with_the_documented_name_and_unit(
    telemetry, book_client, make_book, make_borrower, lend
):
    lend(make_book(), make_borrower())

    metric = telemetry.counter()

    assert metric is not None, f"no metric named {COUNTER_NAME} was recorded"
    assert metric.unit == "1"
    assert metric.data.is_monotonic is True


def test_failed_borrow_marks_the_span_as_error_and_is_not_counted(
    telemetry, book_client, make_borrower
):
    borrower = make_borrower()
    attributes = {"book.id": "9999", "borrower.id": str(borrower["id"])}
    before = telemetry.borrowed_total(**attributes)

    assert book_client.borrow_book(9999, borrower["id"]).status_code == 404

    [span] = telemetry.borrow_spans()
    assert span.status.status_code is StatusCode.ERROR
    assert span.status.description.startswith("BookNotFoundError")
    assert [event.name for event in span.events] == ["exception"]
    assert dict(span.attributes) == {"book.id": 9999, "borrower.id": borrower["id"]}
    assert telemetry.borrowed_total(**attributes) == before
