"""Backfill embeddings for one model over a tenant's chunks, then build its vector indexes.

    uv run python scripts/embed_corpus.py --model bge-small-en-v1.5
    uv run python scripts/embed_corpus.py --model bge-base-en-v1.5 --strategy structure

Resumable and idempotent: only chunks without an embedding for the model are processed, so an
interrupted run continues where it stopped and a finished run does nothing.
"""

import argparse
import asyncio
import time

from sqlalchemy import and_, func, select

from aletheia.core.config import get_settings
from aletheia.infra.database import create_engine, create_sessionmaker
from aletheia.infra.models import Chunk, ChunkEmbedding, Tenant
from aletheia.infra.tenancy import ingest_session
from aletheia.ingestion.chunking import Strategy
from aletheia.retrieval.embeddings import load_embedder
from aletheia.retrieval.indexes import ensure_vector_index
from aletheia.retrieval.indexing import embed_chunks


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--model", required=True)
    parser.add_argument("--tenant", default="acme")
    parser.add_argument("--strategy", nargs="+", choices=[s.value for s in Strategy])
    parser.add_argument("--batch", type=int, default=256)
    args = parser.parse_args()

    settings = get_settings()
    strategies = [Strategy(s) for s in (args.strategy or [s.value for s in Strategy])]
    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)

    async with engine.connect() as conn:
        tenant_id = await conn.scalar(select(Tenant.id).where(Tenant.slug == args.tenant))
    if tenant_id is None:
        raise SystemExit(f"tenant {args.tenant!r} not found — run scripts/ingest_corpus.py first")

    print(f"loading {args.model} ...", flush=True)
    embedder = await asyncio.to_thread(load_embedder, args.model, settings.model_cache_dir)

    missing = (
        select(
            Chunk.id,
            Chunk.tenant_id,
            Chunk.document_id,
            Chunk.strategy,
            Chunk.content,
            Chunk.section,
        )
        .outerjoin(
            ChunkEmbedding,
            and_(ChunkEmbedding.chunk_id == Chunk.id, ChunkEmbedding.model == args.model),
        )
        .where(ChunkEmbedding.chunk_id.is_(None), Chunk.strategy.in_([s.value for s in strategies]))
    )
    async with ingest_session(sessionmaker, tenant_id=tenant_id) as session:
        total = await session.scalar(select(func.count()).select_from(missing.subquery()))

    done, started = 0, time.perf_counter()
    while True:
        async with ingest_session(sessionmaker, tenant_id=tenant_id) as session:
            batch = [
                dict(r._mapping) for r in (await session.execute(missing.limit(args.batch))).all()
            ]
            if not batch:
                break
            done += await embed_chunks(session, embedder, batch)
        rate = done / (time.perf_counter() - started)
        print(f"\r  {done}/{total} chunks  ({rate:.0f}/s)", end="", flush=True)
    print(f"\nembedded {done} chunks in {time.perf_counter() - started:.0f}s")

    async with engine.begin() as conn:  # owner role: DDL
        for strategy in strategies:
            t = time.perf_counter()
            name = await ensure_vector_index(conn, args.model, strategy)
            print(f"index {name} ready ({time.perf_counter() - t:.1f}s)")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
