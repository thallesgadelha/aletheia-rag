"""Write chunk embeddings."""

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from aletheia.infra.models import ChunkEmbedding
from aletheia.retrieval.embeddings import Embedder, passage_text


async def embed_chunks(
    session: AsyncSession,
    embedder: Embedder,
    chunks: Sequence[Mapping[str, Any]],
) -> int:
    """Embed and upsert. Each chunk dict needs: id, tenant_id, document_id, strategy, content,
    section. Must run inside ``ingest_session``."""
    if not chunks:
        return 0
    texts = [passage_text(c["content"], c["section"]) for c in chunks]
    vectors = await asyncio.to_thread(embedder.embed_documents, texts)
    stmt = insert(ChunkEmbedding).values(
        [
            {
                "chunk_id": c["id"],
                "model": embedder.model.name,
                "tenant_id": c["tenant_id"],
                "document_id": c["document_id"],
                "strategy": c["strategy"],
                "embedding": v,
            }
            for c, v in zip(chunks, vectors, strict=True)
        ]
    )
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[ChunkEmbedding.chunk_id, ChunkEmbedding.model],
            set_={"embedding": stmt.excluded.embedding},
        )
    )
    return len(chunks)
