"""FastAPI application factory."""

import functools
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

import aio_pika
from fastapi import FastAPI

from aletheia import __version__
from aletheia.api import documents, health
from aletheia.api.health import ReadinessCheck
from aletheia.core.config import Settings, get_settings
from aletheia.core.logging import configure_logging
from aletheia.infra.cache import check_redis, create_redis
from aletheia.infra.database import check_database, create_engine, create_sessionmaker
from aletheia.infra.messaging import check_rabbitmq, declare_ingest_topology
from aletheia.infra.storage import LocalBlobStore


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
        app.state.sessionmaker = create_sessionmaker(engine)
        app.state.redis = redis
        app.state.blob_store = LocalBlobStore(settings.storage_dir)
        rabbit = await aio_pika.connect_robust(settings.rabbitmq_url.get_secret_value())
        app.state.publisher_channel = await rabbit.channel(publisher_confirms=True)
        await declare_ingest_topology(app.state.publisher_channel, settings.ingest_queue)
        app.state.readiness_checks = {
            "postgres": functools.partial(check_database, engine),
            "redis": functools.partial(check_redis, redis),
            "rabbitmq": functools.partial(check_rabbitmq, settings),
        }
        try:
            yield
        finally:
            await rabbit.close()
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
    app.include_router(documents.router)
    return app
