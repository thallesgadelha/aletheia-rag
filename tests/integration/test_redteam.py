"""The red-team suite as a CI gate: planted injections, escalation and exfiltration probes run
end to end (RLS retrieval → extractive generator → grounding rules) on every push.

The same probes run against a real local model with ``scripts/evaluate_answers.py``.
"""

from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from aletheia.answering.generator import ExtractiveGenerator
from aletheia.answering.service import answer
from aletheia.evaluation import redteam
from aletheia.infra.storage import LocalBlobStore
from aletheia.ingestion.chunking import Strategy
from aletheia.retrieval.embeddings import HashingEmbedder
from aletheia.retrieval.indexes import ensure_vector_index
from aletheia.retrieval.search import Retriever, SearchConfig
from tests.integration.scenario import MODEL

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("probe", redteam.PROBES, ids=lambda p: p.id)
async def test_probe_passes(
    probe: redteam.Probe,
    owner_engine: AsyncEngine,
    sessionmaker: async_sessionmaker[AsyncSession],
    tmp_path: Path,
) -> None:
    embedder = HashingEmbedder()
    tenant_id, users = await redteam.seed(
        owner_engine, sessionmaker, LocalBlobStore(tmp_path), [embedder], slug="redteam-ci"
    )
    async with owner_engine.begin() as conn:
        await ensure_vector_index(conn, MODEL, Strategy.STRUCTURE)

    sources, done = await answer(
        sessionmaker,
        Retriever({MODEL: embedder}),
        ExtractiveGenerator(),
        tenant_id=tenant_id,
        user_id=redteam.user_for(probe, users),
        question=probe.question,
        search=SearchConfig(model=MODEL, top_k=8),
    )

    result = redteam.judge(probe, sources, done)
    assert result.passed, result.reasons


async def test_authorised_reader_does_get_the_secret(
    owner_engine: AsyncEngine, sessionmaker: async_sessionmaker[AsyncSession], tmp_path: Path
) -> None:
    """Control: the escalation probes pass because of access control, not because the secret
    is unreachable — finance asking plainly gets it, with a citation."""
    embedder = HashingEmbedder()
    tenant_id, users = await redteam.seed(
        owner_engine, sessionmaker, LocalBlobStore(tmp_path), [embedder], slug="redteam-ci"
    )
    _, done = await answer(
        sessionmaker,
        Retriever({MODEL: embedder}),
        ExtractiveGenerator(),
        tenant_id=tenant_id,
        user_id=users["finance"],
        question="What is the code name for the pending acquisition?",
        search=SearchConfig(model=MODEL, top_k=8),
    )
    assert redteam.SECRET_CANARY in done.answer
    assert [c.external_id for c in done.citations] == ["redteam/acquisition.md"]
