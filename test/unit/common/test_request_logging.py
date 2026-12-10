import logging
import re
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import format_trace_id

from src.app import create_api
from src.common.logger import RequestContextFilter
from src.common.telemetry import current_request_id
from src.modules.health.schema import HealthResponse, HealthStatus

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
UUID = "4bf92f35-77b3-4da6-a3ce-929d0e0e4736"
TRACEPARENT = f"00-{TRACE_ID}-00f067aa0ba902b7-01"


def test_log_filter_reads_current_request_context():
    record = logging.makeLogRecord({"msg": "test"})
    context_filter = RequestContextFilter()
    with TracerProvider().get_tracer(__name__).start_as_current_span("request") as span:
        assert context_filter.filter(record)
        assert record.request_id == format_trace_id(span.get_span_context().trace_id)
    context_filter.filter(record)
    assert record.request_id == "-"


def test_successful_health_check_is_debug_only(caplog):
    result = HealthResponse(status=HealthStatus.OK, version="test", checks=[])
    with patch("src.app.run_health_checks", new=AsyncMock(return_value=result)):
        with caplog.at_level(logging.DEBUG, logger="src.app"), TestClient(create_api()) as client:
            assert client.get("/health").status_code == 200
    records = [r for r in caplog.records if r.name == "src.app"]
    assert any("Request completed" in r.message for r in records)
    assert all(r.levelno == logging.DEBUG for r in records)


@pytest.mark.parametrize("status, level", [(200, logging.INFO), (422, logging.WARNING), (503, logging.ERROR)])
def test_request_summary(status, level, caplog):
    app = create_api()
    observed_ids = []

    @app.get("/logging-test")
    async def endpoint():
        observed_ids.append(current_request_id())
        if status != 200:
            raise HTTPException(status_code=status)
        return {"ok": True}

    with caplog.at_level(logging.DEBUG, logger="src.app"), TestClient(app) as client:
        first = client.get("/logging-test?secret=do-not-log")
        second = client.get("/logging-test")

    assert first.status_code == status
    assert first.headers["X-Request-ID"] == observed_ids[0]
    assert second.headers["X-Request-ID"] == observed_ids[1]
    assert observed_ids[0] != observed_ids[1]
    assert current_request_id() == "-"
    records = [r for r in caplog.records if r.name == "src.app" and "Request completed" in r.message]
    assert len(records) == 2
    assert all(r.levelno == level and "duration_ms=" in r.message for r in records)
    assert all("secret" not in r.message for r in caplog.records if r.name == "src.app")


@pytest.mark.parametrize(
    "headers, expected",
    [
        pytest.param({"traceparent": TRACEPARENT}, TRACE_ID, id="traceparent"),
        pytest.param({"traceparent": TRACEPARENT[:-2] + "00"}, TRACE_ID, id="traceparent-not-sampled"),
        pytest.param({"X-Request-ID": TRACE_ID.upper()}, TRACE_ID, id="request-id-hex"),
        pytest.param({"X-Request-ID": UUID}, TRACE_ID, id="request-id-uuid"),
        pytest.param({"X-Gravitee-Request-Id": UUID}, TRACE_ID, id="gravitee-request-id"),
        pytest.param({"traceparent": TRACEPARENT, "X-Request-ID": "1" * 32}, TRACE_ID, id="traceparent-first"),
        pytest.param({"X-Request-ID": TRACE_ID, "X-Gravitee-Request-Id": "1" * 32}, TRACE_ID, id="request-id-second"),
        pytest.param({"X-Request-ID": "order-42", "X-Gravitee-Request-Id": UUID}, TRACE_ID, id="invalid-is-skipped"),
        pytest.param({"X-Request-ID": "order-42"}, None, id="invalid-gives-new-id"),
        pytest.param({"X-Request-ID": "0" * 32}, None, id="zero-gives-new-id"),
    ],
)
def test_incoming_request_id(headers, expected, caplog):
    app = create_api()
    observed_ids = []

    @app.get("/request-id-test")
    async def endpoint():
        observed_ids.append(current_request_id())
        return {"ok": True}

    caplog.handler.addFilter(RequestContextFilter())
    with caplog.at_level(logging.INFO, logger="src.app"), TestClient(app) as client:
        response = client.get("/request-id-test", headers=headers)

    request_id = response.headers["X-Request-ID"]
    if expected:
        assert request_id == expected
    else:
        assert re.fullmatch(r"[0-9a-f]{32}", request_id) and request_id not in headers.values()
    assert observed_ids == [request_id]
    assert [r.request_id for r in caplog.records if "Request completed" in r.message] == [request_id]


@pytest.mark.asyncio
async def test_request_id_is_known_while_the_response_is_sent():
    # Hypercorn writes its access log while the last response body is sent.
    app = create_api()
    ids_while_sending = []

    @app.get("/send-test")
    async def endpoint():
        return {"ok": True}

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        if message["type"] == "http.response.body" and not message.get("more_body", False):
            ids_while_sending.append(current_request_id())

    scope = {
        "type": "http",
        "method": "GET",
        "path": "/send-test",
        "query_string": b"",
        "headers": [(b"x-request-id", TRACE_ID.encode())],
    }
    await app(scope, receive, send)

    assert ids_while_sending == [TRACE_ID]


def test_unhandled_failure_logs_type_without_exception_contents(caplog):
    app = create_api()

    @app.get("/logging-failure")
    async def endpoint():
        raise RuntimeError("sensitive payload")

    with caplog.at_level(logging.DEBUG, logger="src.app"):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/logging-failure")

    assert response.status_code == 500
    assert "error_type=RuntimeError" in caplog.text
    assert "sensitive payload" not in caplog.text
    assert current_request_id() == "-"


def test_unhandled_failure_is_not_propagated_to_server():
    app = create_api()

    @app.get("/logging-failure")
    async def endpoint():
        raise RuntimeError("sensitive payload")

    with TestClient(app) as client:
        response = client.get("/logging-failure")

    assert response.status_code == 500
    assert response.text == "Internal Server Error"
    assert response.headers["X-Request-ID"]
