"""Queue every document whose chunks came from an older ingestion pipeline (ADR-0014).

    uv run python scripts/reprocess_stale.py            # all tenants
    uv run python scripts/reprocess_stale.py --dry-run  # only count

Run after a deploy that bumps ``PARSER_VERSION``/``CHUNKER_VERSION`` or changes the chunking
settings. The worker re-processes each job; stale documents keep serving their old chunks until
the new ones are ready, and documents whose chunks come out identical keep their embeddings.
"""

import argparse
import asyncio

import aio_pika
from sqlalchemy import or_, select

from aletheia.core.config import get_settings
from aletheia.infra.database import create_engine, create_sessionmaker
from aletheia.infra.messaging import declare_ingest_topology, publish_ingest_job
from aletheia.infra.models import Document, DocumentStatus, Tenant
from aletheia.infra.tenancy import ingest_session
from aletheia.ingestion.chunking import ChunkingConfig
from aletheia.ingestion.service import IngestJob, pipeline_version


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    settings = get_settings()
    current = pipeline_version(
        ChunkingConfig(settings.chunk_max_tokens, settings.chunk_overlap_tokens)
    )
    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)
    async with engine.connect() as conn:
        tenants = (await conn.execute(select(Tenant.id, Tenant.slug))).all()

    jobs: list[IngestJob] = []
    for tenant_id, slug in tenants:
        async with ingest_session(sessionmaker, tenant_id=tenant_id) as session:
            stale = (
                await session.execute(
                    select(Document.id, Document.content_hash).where(
                        Document.status.in_([DocumentStatus.READY, DocumentStatus.FAILED]),
                        or_(Document.pipeline.is_(None), Document.pipeline != current),
                    )
                )
            ).all()
        print(f"{slug}: {len(stale)} stale document(s)")
        jobs += [IngestJob(tenant_id=tenant_id, document_id=d, content_hash=h) for d, h in stale]
    await engine.dispose()

    if args.dry_run or not jobs:
        print(f"pipeline {current} · {len(jobs)} job(s){' (dry run)' if args.dry_run else ''}")
        return
    connection = await aio_pika.connect_robust(settings.rabbitmq_url.get_secret_value())
    async with connection:
        channel = await connection.channel(publisher_confirms=True)
        await declare_ingest_topology(channel, settings.ingest_queue)
        for job in jobs:
            await publish_ingest_job(channel, settings.ingest_queue, job)
    print(f"pipeline {current} · queued {len(jobs)} job(s)")


if __name__ == "__main__":
    asyncio.run(main())
