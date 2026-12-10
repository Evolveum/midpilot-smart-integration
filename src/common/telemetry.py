# Copyright (c) 2010-2025 Evolveum and contributors
#
# Licensed under the EUPL-1.2 or later.

"""
Request tracing with OpenTelemetry. Every request runs in one OpenTelemetry trace, and its trace id is the request id.
"""

import re

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.propagate import set_global_textmap
from opentelemetry.propagators.composite import CompositePropagator
from opentelemetry.propagators.textmap import (
    CarrierT,
    Getter,
    Setter,
    TextMapPropagator,
    default_getter,
    default_setter,
)
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.id_generator import RandomIdGenerator
from opentelemetry.trace import NonRecordingSpan, SpanContext, TraceFlags, format_trace_id
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

REQUEST_ID_HEADER = "X-Request-ID"

# Read in this order when no traceparent header is present. Gravitee adds its own request id to every request.
_INCOMING_REQUEST_ID_HEADERS = (REQUEST_ID_HEADER, "X-Gravitee-Request-Id")

_REQUEST_ID_FORMAT = re.compile(
    r"[0-9a-f]{32}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
    re.IGNORECASE,
)

# The provider only creates the trace ids. No exporter is configured, so spans stay in the process.
_tracer_provider = TracerProvider()

_id_generator = RandomIdGenerator()


class RequestIdPropagator(TextMapPropagator):
    """
    Takes the trace id from a request id header when the traceparent header gave none.

    A value of 32 hex digits or a UUID is accepted, because a trace id has 128 bits. Other values are ignored.
    The request id is not sent to other services, so nothing is injected.
    """

    def extract(
        self,
        carrier: CarrierT,
        context: Context | None = None,
        getter: Getter[CarrierT] = default_getter,
    ) -> Context:
        if context is None:
            context = Context()
        if trace.get_current_span(context).get_span_context().is_valid:
            return context

        for header in _INCOMING_REQUEST_ID_HEADERS:
            trace_id = _parse_trace_id(getter.get(carrier, header))
            if trace_id is not None:
                # Sampled, so the request is recorded as it is for a new trace.
                parent = SpanContext(
                    trace_id=trace_id,
                    span_id=_id_generator.generate_span_id(),
                    is_remote=True,
                    trace_flags=TraceFlags(TraceFlags.SAMPLED),
                )
                return trace.set_span_in_context(NonRecordingSpan(parent), context)
        return context

    def inject(
        self,
        carrier: CarrierT,
        context: Context | None = None,
        setter: Setter[CarrierT] = default_setter,
    ) -> None:
        return None

    @property
    def fields(self) -> set[str]:
        return set(_INCOMING_REQUEST_ID_HEADERS)


def _parse_trace_id(values: list[str] | None) -> int | None:
    """
    Returns the trace id held by a request id header, or None for a missing or invalid value.
    """
    if not values or not _REQUEST_ID_FORMAT.fullmatch(values[0]):
        return None
    trace_id = int(values[0].replace("-", ""), 16)
    return trace_id if trace_id != trace.INVALID_TRACE_ID else None


def instrument_app(app: FastAPI) -> None:
    """
    Runs every request of the application in its own OpenTelemetry trace.

    The traceparent header is read first, then the request id headers.
    """
    set_global_textmap(CompositePropagator([TraceContextTextMapPropagator(), RequestIdPropagator()]))
    FastAPIInstrumentor.instrument_app(app, tracer_provider=_tracer_provider)


def current_request_id() -> str:
    """
    Returns the id of the request being processed, or "-" outside a request.
    """
    span_context = trace.get_current_span().get_span_context()
    return format_trace_id(span_context.trace_id) if span_context.is_valid else "-"
