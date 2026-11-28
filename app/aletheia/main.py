"""FastAPI application factory."""

import functools
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

from fastapi import FastAPI

from aletheia import __version__
from aletheia.api import health
from aletheia.api.health import ReadinessCheck
from aletheia.core.config import Settings, get_settings
from aletheia.core.logging import configure_logging
from aletheia.infra.cache import check_redis, create_redis
from aletheia.infra.database import check_database, create_engine
from aletheia.infra.messaging import check_rabbitmq


def create_app(
    settings: Settings | None = None,
    readiness_checks: Mapping[str, ReadinessCheck] | None = None,
) -> FastAPI:
    """Build the app.

    ``readiness_checks`` lets tests replace real dependencies; when it is given,
    no connection to Postgres, Redis or RabbitMQ is opened.
    """
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = settings
        if readiness_checks is not None:
            app.state.readiness_checks = dict(readiness_checks)
            yield
            return

        engine = create_engine(settings)
        redis = create_redis(settings)
        app.state.engine = engine
        app.state.redis = redis
        app.state.readiness_checks = {
            "postgres": functools.partial(check_database, engine),
            "redis": functools.partial(check_redis, redis),
            "rabbitmq": functools.partial(check_rabbitmq, settings),
        }
        try:
            yield
        finally:
            await redis.aclose()
            await engine.dispose()

    app = FastAPI(
        title="Aletheia",
        summary="Truth, grounded in your knowledge.",
        description="Enterprise knowledge retrieval with grounded, cited answers.",
        version=__version__,
        lifespan=lifespan,
    )
    app.include_router(health.router)
    return app
