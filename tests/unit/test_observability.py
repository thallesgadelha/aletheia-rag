import logging

from fastapi.testclient import TestClient

from aletheia.core.config import Settings
from aletheia.core.observability import RequestIdFilter, request_id_var
from aletheia.main import create_app


async def _ok() -> None:
    return None


def _client() -> TestClient:
    return TestClient(create_app(Settings(env="test"), readiness_checks={"db": _ok}))


def test_every_response_carries_a_request_id() -> None:
    with _client() as client:
        generated = client.get("/health/live").headers["x-request-id"]
        echoed = client.get("/health/live", headers={"X-Request-ID": "abc-123"})
        rejected = client.get("/health/live", headers={"X-Request-ID": "bad id\nwith newline"})

    assert len(generated) == 32
    assert echoed.headers["x-request-id"] == "abc-123"
    assert rejected.headers["x-request-id"] != "bad id\nwith newline"


def test_metrics_use_route_templates_not_raw_paths() -> None:
    with _client() as client:
        client.get("/health/ready")
        client.get("/v1/documents/00000000-0000-0000-0000-000000000000")  # 401, but routed
        body = client.get("/metrics").text

    assert 'aletheia_http_requests_total{method="GET",route="/health/ready",status="200"}' in body
    assert 'route="/v1/documents/{document_id}"' in body
    assert "00000000-0000" not in body  # no unbounded label values
    assert 'route="/metrics"' not in body


def test_log_records_get_the_current_request_id() -> None:
    record = logging.makeLogRecord({"msg": "x"})
    token = request_id_var.set("req-1")
    try:
        RequestIdFilter().filter(record)
    finally:
        request_id_var.reset(token)
    assert record.request_id == "req-1"  # type: ignore[attr-defined]
