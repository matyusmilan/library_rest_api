from collections.abc import Callable

from opentelemetry import metrics, trace
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import ConsoleMetricExporter, PeriodicExportingMetricReader
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter


def configure_otel() -> Callable[[], None]:
    """Configure OpenTelemetry with console exporters; use OTLP exporters in production.

    Returns a function that flushes and shuts both providers down. Spans and metrics are
    exported in batches, so whatever is still buffered when the server stops is lost unless
    that function runs.
    """
    # Tracing
    tracer_provider = TracerProvider()
    tracer_provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
    trace.set_tracer_provider(tracer_provider)

    # Metrics
    reader = PeriodicExportingMetricReader(ConsoleMetricExporter(), export_interval_millis=15_000)
    meter_provider = MeterProvider(metric_readers=[reader])
    metrics.set_meter_provider(meter_provider)

    def shutdown_otel() -> None:
        tracer_provider.shutdown()
        meter_provider.shutdown()

    return shutdown_otel
