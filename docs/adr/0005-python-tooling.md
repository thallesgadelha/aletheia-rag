# ADR-0005: uv, ruff and strict mypy for the Python toolchain

- **Status:** Accepted
- **Date:** 2026-11-28

## Decision

- **uv** for dependency resolution, the lockfile (`uv.lock`) and virtualenvs; the Docker image is
  built from the same lockfile.
- **ruff** for linting (including bugbear, async and bandit rules) and formatting.
- **mypy --strict** with the pydantic plugin over application, tests and scripts.
- **pytest**: unit tests run everywhere; tests marked `integration` need Postgres, Redis and
  RabbitMQ and run in CI against service containers.
- Application code lives in `app/aletheia` (importable package), migrations in `app/migrations`.

## Consequences

Fast, reproducible installs and one command (`make check`) that mirrors CI.
