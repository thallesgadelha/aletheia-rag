"""Load the evaluation corpus into a tenant, through the same ingestion service the API uses.

    uv run python scripts/ingest_corpus.py                       # whole corpus into "acme"
    uv run python scripts/ingest_corpus.py --only legal --limit 20

Provisions the tenant, one group per access group in evaluations/corpus.toml and one demo
user per persona, then registers and processes every Markdown page. Idempotent: a second run
reports every document as unchanged and writes nothing. After a parser or chunker change
(ADR-0014) documents are re-processed; those whose chunks come out identical keep their chunks
and embeddings.
"""

import argparse
import asyncio
import time
from collections import Counter
from pathlib import Path

from sqlalchemy import func, select

from aletheia.admin.bootstrap import ensure_groups, ensure_tenant, ensure_user
from aletheia.core.config import get_settings
from aletheia.evaluation.corpus import PUBLIC_GROUP, load_manifest
from aletheia.evaluation.golden_set import load_golden_set
from aletheia.infra.database import create_engine, create_sessionmaker
from aletheia.infra.models import Chunk, Document
from aletheia.infra.storage import LocalBlobStore
from aletheia.infra.tenancy import ingest_session
from aletheia.ingestion.chunking import ChunkingConfig
from aletheia.ingestion.service import (
    DocumentInput,
    IngestJob,
    PermanentIngestError,
    ProcessOutcome,
    pipeline_version,
    register_document,
    run_ingest_job,
)

REPO_ROOT = Path(__file__).resolve().parent.parent

# Demo personas (docs/product/problem-statement.md). Everyone is also in all-employees.
PERSONAS = {
    "nina": ("Nina (Engineering)", ["engineering"]),
    "sam": ("Sam (Security)", ["security"]),
    "priya": ("Priya (People)", ["people"]),
    "lena": ("Lena (Legal)", ["legal"]),
    "felix": ("Felix (Finance)", ["finance"]),
    "rafael": ("Rafael (Sales)", ["sales"]),
    "dan": (
        "Dan (Knowledge admin)",
        ["engineering", "security", "people", "legal", "finance", "sales"],
    ),
}


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--tenant", default="acme")
    parser.add_argument("--tenant-name", default="Acme Corp")
    parser.add_argument("--only", nargs="+", metavar="SECTION")
    parser.add_argument("--limit", type=int, help="at most N documents (quick runs)")
    parser.add_argument("--concurrency", type=int, default=8)
    args = parser.parse_args()

    settings = get_settings()
    manifest = load_manifest(REPO_ROOT / "evaluations/corpus.toml")
    corpus_root = REPO_ROOT / "data/corpus" / manifest.source.name
    if not corpus_root.is_dir():
        raise SystemExit(f"{corpus_root} not found — run `make corpus` first")

    engine = create_engine(settings)
    sessionmaker = create_sessionmaker(engine)
    blob_store = LocalBlobStore(settings.storage_dir)
    config = ChunkingConfig(settings.chunk_max_tokens, settings.chunk_overlap_tokens)
    pipeline = pipeline_version(config)

    async with engine.begin() as conn:
        tenant_id = await ensure_tenant(conn, args.tenant, args.tenant_name)
        await ensure_groups(conn, tenant_id, manifest.groups - {PUBLIC_GROUP})
        users = {
            name: await ensure_user(
                conn, tenant_id, email=f"{name}@{args.tenant}.test", display_name=label, groups=gs
            )
            for name, (label, gs) in PERSONAS.items()
        }

    files: list[tuple[str, str, Path]] = []
    for section in manifest.sections:
        if args.only and section.path not in args.only:
            continue
        for path in sorted((corpus_root / manifest.source.root / section.path).rglob("*.md")):
            files.append((str(path.relative_to(corpus_root)), section.group, path))
    files = files[: args.limit] if args.limit else files

    semaphore = asyncio.Semaphore(args.concurrency)
    failures: list[tuple[str, str]] = []

    async def ingest(external_id: str, group: str, path: Path) -> str:
        async with semaphore:
            async with ingest_session(sessionmaker, tenant_id=tenant_id) as session:
                registered = await register_document(
                    session,
                    blob_store,
                    tenant_id=tenant_id,
                    document=DocumentInput(
                        source=manifest.source.name,
                        external_id=external_id,
                        data=await asyncio.to_thread(path.read_bytes),
                        acl=[group],
                    ),
                    pipeline=pipeline,
                )
            if not registered.needs_processing:
                return "unchanged"
            job = IngestJob(
                tenant_id=tenant_id,
                document_id=registered.document_id,
                content_hash=registered.content_hash,
            )
            try:
                result = await run_ingest_job(sessionmaker, blob_store, job, config=config)
            except PermanentIngestError as exc:
                failures.append((external_id, str(exc)))
                return "failed"
            if result.outcome is ProcessOutcome.UNCHANGED_CHUNKS:
                return "reprocessed, chunks kept"
            return registered.outcome.value

    started = time.perf_counter()
    outcomes = Counter(await asyncio.gather(*(ingest(*f) for f in files)))
    elapsed = time.perf_counter() - started

    async with ingest_session(sessionmaker, tenant_id=tenant_id) as session:
        per_strategy = dict(
            (
                await session.execute(select(Chunk.strategy, func.count()).group_by(Chunk.strategy))
            ).all()
        )
        by_status = dict(
            (
                await session.execute(
                    select(Document.status, func.count()).group_by(Document.status)
                )
            ).all()
        )
        ready = set(
            (
                await session.scalars(
                    select(Document.external_id).where(Document.status == "ready")
                )
            ).all()
        )
    await engine.dispose()

    print(f"tenant {args.tenant} ({tenant_id}) — {len(files)} documents in {elapsed:.1f}s")
    for outcome in (
        "created",
        "updated",
        "reprocess",
        "reprocessed, chunks kept",
        "unchanged",
        "failed",
    ):
        print(f"  {outcome:<25} {outcomes.get(outcome, 0)}")
    reasons = Counter(reason for _, reason in failures)
    for reason, n in reasons.most_common():
        print(f"    {n:>4} x {reason}")
    print("documents by status: " + ", ".join(f"{k}={v}" for k, v in sorted(by_status.items())))
    print("chunks per strategy: " + ", ".join(f"{k}={v}" for k, v in sorted(per_strategy.items())))
    print("demo users: " + ", ".join(f"{n}={u}" for n, u in users.items()))

    golden = load_golden_set(REPO_ROOT / "evaluations/golden_set.jsonl")
    sources = {s.path for item in golden for s in item.expected_sources}
    if not args.only and not args.limit:
        missing = sorted(sources - ready)
        print(
            f"golden-set sources ingested and ready: {len(sources) - len(missing)}/{len(sources)}"
        )
        for source in missing:
            print(f"  ✗ {source}")


if __name__ == "__main__":
    asyncio.run(main())
