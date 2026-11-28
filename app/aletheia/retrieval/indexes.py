"""Per-(model, strategy) HNSW indexes on ``chunk_embeddings``.

``chunk_embeddings.embedding`` has no fixed dimension, so each index is an *expression* index on
``embedding::vector(<dim>)``, *partial* on ``model`` and ``strategy``. Queries must use the same
expression and predicates (see ``aletheia.retrieval.search``) for the planner to pick them.

DDL needs the owner role: call from admin scripts, not from request handlers.
"""

import hashlib
import re

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from aletheia.ingestion.chunking import Strategy
from aletheia.retrieval.embeddings import get_model


def index_name(model: str, strategy: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", model.lower()).strip("_")
    name = f"ix_emb_{slug}_{strategy}"
    if len(name) > 63:
        digest = hashlib.sha1(name.encode()).hexdigest()[:8]  # noqa: S324 — a name, not security
        name = f"{name[:54]}_{digest}"
    return name


async def ensure_vector_index(conn: AsyncConnection, model: str, strategy: Strategy) -> str:
    spec = get_model(model)  # validates the model name: it is interpolated below
    strategy = Strategy(strategy)
    name = index_name(spec.name, strategy.value)
    await conn.execute(
        text(
            f"CREATE INDEX IF NOT EXISTS {name} ON chunk_embeddings "
            f"USING hnsw ((embedding::vector({spec.dim})) vector_cosine_ops) "
            f"WHERE model = '{spec.name}' AND strategy = '{strategy.value}'"
        )
    )
    return name
