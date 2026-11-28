"""Ingestion worker: consumes jobs from RabbitMQ and turns documents into chunks.

    python -m aletheia.worker

Acknowledgement policy:
* processed / duplicate / superseded  → ack
* bad input (PermanentIngestError)    → ack; the document is marked ``failed`` with the reason
* anything else (bug, outage)         → reject without requeue → dead-letter queue
"""

import asyncio
import logging
import signal
from collections.abc import Sequence

import aio_pika
from aio_pika.abc import AbstractIncomingMessage
from prometheus_client import start_http_server
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from aletheia.core.config import Settings, get_settings
from aletheia.core.logging import configure_logging
from aletheia.core.observability import INGEST_JOBS
from aletheia.infra.database import create_engine, create_sessionmaker
from aletheia.infra.messaging import declare_ingest_topology
from aletheia.infra.storage import BlobStore, LocalBlobStore
from aletheia.ingestion.chunking import ChunkingConfig
from aletheia.ingestion.service import IngestJob, PermanentIngestError, run_ingest_job
from aletheia.retrieval.embeddings import Embedder, load_embedder

logger = logging.getLogger("aletheia.worker")


class IngestHandler:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        blob_store: BlobStore,
        settings: Settings,
        embedders: Sequence[Embedder] = (),
    ) -> None:
        self._embedders = list(embedders)
        self._sessionmaker = sessionmaker
        self._blob_store = blob_store
        self._settings = settings
        self._config = ChunkingConfig(
            max_tokens=settings.chunk_max_tokens, overlap_tokens=settings.chunk_overlap_tokens
        )

    async def __call__(self, message: AbstractIncomingMessage) -> None:
        try:
            job = IngestJob.model_validate_json(message.body)
        except ValidationError:
            logger.error("malformed job", extra={"message_id": message.message_id})
            await message.reject(requeue=False)
            return

        log = {"document_id": str(job.document_id), "tenant_id": str(job.tenant_id)}
        try:
            result = await run_ingest_job(
                self._sessionmaker,
                self._blob_store,
                job,
                config=self._config,
                parse_timeout=self._settings.parse_timeout_seconds,
                embedders=self._embedders,
            )
        except PermanentIngestError as exc:
            INGEST_JOBS.labels("failed").inc()
            logger.warning("document failed", extra={**log, "reason": str(exc)})
            await message.ack()
        except Exception:
            INGEST_JOBS.labels("dead_lettered").inc()
            logger.exception("job dead-lettered", extra=log)
            await message.reject(requeue=False)
        else:
            INGEST_JOBS.labels(result.outcome.value).inc()
            logger.info(
                "job done", extra={**log, "outcome": result.outcome, "chunks": result.chunks}
            )
            await message.ack()


async def run(settings: Settings, stop: asyncio.Event) -> None:
    start_http_server(settings.worker_metrics_port)  # Prometheus scrape target
    engine = create_engine(settings)
    embedders = [
        await asyncio.to_thread(load_embedder, name, settings.model_cache_dir)
        for name in settings.embedding_models
    ]
    handler = IngestHandler(
        create_sessionmaker(engine), LocalBlobStore(settings.storage_dir), settings, embedders
    )
    connection = await aio_pika.connect_robust(settings.rabbitmq_url.get_secret_value())
    try:
        channel = await connection.channel()
        await channel.set_qos(prefetch_count=settings.worker_prefetch)
        queue = await declare_ingest_topology(channel, settings.ingest_queue)
        tag = await queue.consume(handler)
        logger.info("worker ready", extra={"prefetch": settings.worker_prefetch})
        await stop.wait()
        await queue.cancel(tag)  # stop taking new jobs; in-flight ones finish before close
    finally:
        await connection.close()
        await engine.dispose()


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)

    async def _main() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, stop.set)
        await run(settings, stop)

    asyncio.run(_main())


if __name__ == "__main__":
    main()
