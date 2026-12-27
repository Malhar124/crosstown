"""Traces and metrics. Request IDs go in traces only: as metric labels they make too many time series."""

import os

from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

FIRST_TOKEN_BUCKETS = (0.1, 0.25, 0.5, 1, 2, 3, 5, 10, 20, 60)


class Telemetry:
    def __init__(self) -> None:
        self.exporting = bool(os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"))
        resource = Resource.create({"service.name": "crosstown-gateway"})
        self.traces = TracerProvider(resource=resource)
        if self.exporting:
            self.traces.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        view = View(
            instrument_name="crosstown.first_token",
            aggregation=ExplicitBucketHistogramAggregation(FIRST_TOKEN_BUCKETS),
        )
        readers = [PeriodicExportingMetricReader(OTLPMetricExporter(), 10_000)] if self.exporting else []
        self.metrics = MeterProvider(readers, resource, views=[view])
        self.tracer = self.traces.get_tracer("crosstown")
        meter = self.metrics.get_meter("crosstown")
        self.requests = meter.create_counter("crosstown.requests")
        self.fallbacks = meter.create_counter("crosstown.fallbacks")
        self.tokens = meter.create_counter("crosstown.tokens")
        self.cost = meter.create_counter("crosstown.cost_usd")
        self.first_token = meter.create_histogram("crosstown.first_token", unit="s")

    def close(self) -> None:
        self.traces.shutdown()
        self.metrics.shutdown()
