import asyncio
from collections.abc import Mapping

from fastapi.testclient import TestClient

from aletheia.api.health import ReadinessCheck
from aletheia.core.config import Settings
from aletheia.main import create_app


async def _ok() -> None:
    return None


async def _broken() -> None:
    raise ConnectionRefusedError("postgres://user:secret@db is down")


async def _slow() -> None:
    await asyncio.sleep(5)


def _client(checks: Mapping[str, ReadinessCheck]) -> TestClient:
    settings = Settings(env="test", readiness_timeout_seconds=0.2)
    return TestClient(create_app(settings=settings, readiness_checks=checks))


def test_live_never_touches_dependencies() -> None:
    with _client({"postgres": _broken}) as client:
        response = client.get("/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_ready_when_every_dependency_answers() -> None:
    with _client({"postgres": _ok, "redis": _ok}) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert set(body["checks"]) == {"postgres", "redis"}


def test_not_ready_returns_503_and_hides_error_details() -> None:
    with _client({"postgres": _broken, "redis": _ok}) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "fail"
    assert body["checks"]["postgres"] == {
        "status": "fail",
        "latency_ms": body["checks"]["postgres"]["latency_ms"],
        "error": "ConnectionRefusedError",
    }
    assert "secret" not in response.text
    assert body["checks"]["redis"]["status"] == "ok"


def test_slow_dependency_times_out() -> None:
    with _client({"rabbitmq": _slow}) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["checks"]["rabbitmq"]["error"] == "TimeoutError"
