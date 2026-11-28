"""Runs against real services: `docker compose up -d postgres redis rabbitmq`."""

import pytest
from fastapi.testclient import TestClient

from aletheia.core.config import Settings
from aletheia.main import create_app

pytestmark = pytest.mark.integration


def test_ready_against_real_dependencies() -> None:
    with TestClient(create_app(settings=Settings())) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200, response.text
    assert {name: check["status"] for name, check in response.json()["checks"].items()} == {
        "postgres": "ok",
        "redis": "ok",
        "rabbitmq": "ok",
    }
