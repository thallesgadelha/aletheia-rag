# Architecture

> Living document. "Built" means it exists in `main` today; everything else is the target.

## Components

| Component | Responsibility | Status |
|---|---|---|
| **API** (FastAPI) | Upload, ask, admin and health endpoints; auth; streaming answers (SSE) | Health, upload and document status built; dev auth only |
| **Ingestion workers** | Consume jobs from RabbitMQ: parse → dedupe (content hash) → chunk → embed → index | Built: parse → chunk (3 strategies) → embed (configured models) ([ADR-0007](docs/adr/0007-ingestion-pipeline.md)) |
| **PostgreSQL + pgvector** | Tenants, users, groups, documents, chunks, embeddings, ACL; RLS for isolation | Schema, roles and RLS built (migrations 0001–0003) |
| **Retrieval** | Full-text + vector search, RRF fusion, reranking, ACL filter in SQL | Built: `POST /v1/search`, per-model HNSW indexes, iterative scans ([ADR-0008](docs/adr/0008-retrieval.md)) |
| **Generation** | Prompt assembly, Claude with native citations, grounding rules, refusal, SSE | Built: `POST /v1/ask`, `POST /v1/ask/stream` ([ADR-0009](docs/adr/0009-grounded-answers.md)) |
| **Evaluation** | Golden set, retrieval metrics, Ragas, CI regression gate | Golden set and retrieval benchmark built ([BENCHMARKS.md](BENCHMARKS.md)); Ragas and CI gate in week 3 |
| **Redis** | Cache, rate limiting | Readiness check built |
| **Observability** | Request IDs, JSON access logs, Prometheus metrics incl. cost per tenant | Built ([ADR-0011](docs/adr/0011-observability.md)); distributed tracing not in v1 |
| **Web** (React) | Ask with streaming citations, search, upload, persona switcher | Built ([ADR-0010](docs/adr/0010-web-client.md)) |

## Request flows

**Ingestion (async)**

```
POST /documents ─► store original + metadata ─► publish job ─► RabbitMQ
                                                         │
worker ◄─────────────────────────────────────────────────┘
  parse ─► normalise ─► hash (skip if unchanged) ─► chunk ─► embed (batched) ─► upsert chunks + ACL
```

**Question answering**

```
POST /ask (user, tenant, groups)
  ─► lexical top-k  ┐  both filtered by tenant + ACL inside SQL (RLS)
  ─► vector top-k   ┘
  ─► RRF fusion ─► rerank ─► evidence threshold
        ├─ below threshold ─► "not found in the documents you can access"
        └─ above ─► LLM with numbered evidence ─► answer + citations ─► stream
```

## Key properties

- **Permission filtering happens before ranking**, never after: restricted chunks never reach the
  reranker, the prompt or the logs.
- **Idempotent ingestion**: content hashes make re-ingestion a no-op.
- **Provider-agnostic generation**: a small interface wraps the LLM provider; swapping models is a
  config change measured by the benchmark.
- **Evaluation in CI**: a golden-set subset runs per PR; leakage > 0 fails the build.

## Repository layout

| Path | Purpose |
|---|---|
| `app/aletheia/` | Application package (api, core, infra, evaluation, …) |
| `app/migrations/` | Alembic migrations |
| `evaluations/` | Corpus manifest and golden set (versioned data) |
| `scripts/` | Corpus fetch, golden-set validation, later benchmarks |
| `tests/` | Unit and integration tests |
| `docs/` | Product brief, ADRs, evaluation guidelines |
| `web/` | React UI (Vite, TypeScript, Tailwind), served by nginx in Docker |

Decisions: [docs/adr](docs/adr).
