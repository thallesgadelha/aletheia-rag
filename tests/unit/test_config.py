import pytest

from aletheia.core.config import Settings


def test_reads_prefixed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ALETHEIA_ENV", "staging")
    monkeypatch.setenv("ALETHEIA_DATABASE_URL", "postgresql+asyncpg://u:p@db:5432/x")

    settings = Settings(_env_file=None)

    assert settings.env == "staging"
    assert settings.database_url.get_secret_value().endswith("@db:5432/x")


def test_connection_urls_are_not_leaked_in_repr() -> None:
    settings = Settings(_env_file=None)

    assert "aletheia:aletheia" not in repr(settings)
