"""FastAPI application factory."""

import asyncio
import functools
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

import aio_pika
import anthropic
import httpx2
from fastapi import FastAPI, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from aletheia import __version__
from aletheia.answering.generator import AnswerGenerator, ClaudeGenerator, ExtractiveGenerator
from aletheia.answering.local import OllamaGenerator
from aletheia.api import ask, documents, health, identity, search
from aletheia.api.health import ReadinessCheck
from aletheia.core.config import Settings, get_settings
from aletheia.core.logging import configure_logging
from aletheia.core.observability import RequestContextMiddleware
from aletheia.infra.cache import check_redis, create_redis
from aletheia.infra.database import check_database, create_engine, create_sessionmaker
from aletheia.infra.messaging import check_rabbitmq, declare_ingest_topology
from aletheia.infra.storage import LocalBlobStore
from aletheia.retrieval.embeddings import load_embedder
from aletheia.retrieval.rerank import FastEmbedReranker
from aletheia.retrieval.search import Retriever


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
        app.state.retriever = await asyncio.to_thread(_build_retriever, settings)
        app.state.generator = _build_generator(settings)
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
            if close := getattr(app.state.generator, "aclose", None):
                await close()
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
    app.add_middleware(RequestContextMiddleware)
    app.add_route("/metrics", _metrics, include_in_schema=False)
    app.include_router(health.router)
    app.include_router(documents.router)
    app.include_router(search.router)
    app.include_router(ask.router)
    app.include_router(identity.router)
    return app


def _build_retriever(settings: Settings) -> Retriever:
    """Loads model files once per process (seconds, a few hundred MB of RAM)."""
    embedders = {
        name: load_embedder(name, settings.model_cache_dir) for name in settings.embedding_models
    }
    reranker = (
        FastEmbedReranker(settings.reranker_model, settings.model_cache_dir)
        if settings.reranker_model
        else None
    )
    return Retriever(embedders, reranker)


def _build_generator(settings: Settings) -> AnswerGenerator:
    if settings.llm_provider == "extractive":
        return ExtractiveGenerator()
    if settings.llm_provider == "ollama":
        http = httpx2.AsyncClient(
            base_url=settings.ollama_url, timeout=settings.ollama_timeout_seconds
        )
        return OllamaGenerator(http, model=settings.ollama_model, num_ctx=settings.ollama_num_ctx)
    key = settings.anthropic_api_key.get_secret_value() if settings.anthropic_api_key else None
    client = anthropic.AsyncAnthropic(api_key=key) if key else anthropic.AsyncAnthropic()
    return ClaudeGenerator(
        client,
        model=settings.llm_model,
        effort=settings.llm_effort,
        max_tokens=settings.llm_max_tokens,
    )


async def _metrics(_: Request) -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
