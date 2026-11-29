# Architecture Decision Records

Short records of decisions that shape the system: context, decision, consequences.
New ADRs are numbered sequentially and never rewritten — a later ADR supersedes an earlier one.

| # | Decision | Status |
|---|---|---|
| [0001](0001-v1-scope.md) | Scope v1 to uploads, ACL-aware hybrid retrieval and evaluation; connectors in v2 | Accepted |
| [0002](0002-evaluation-corpus.md) | Use a pinned GitLab Handbook subset as the evaluation corpus | Accepted |
| [0003](0003-own-retrieval-layer.md) | Implement chunking, hybrid search and fusion in-house; LlamaIndex for parsing only | Accepted |
| [0004](0004-postgres-as-single-store.md) | PostgreSQL + pgvector as the single store for documents, vectors and ACL | Accepted |
| [0005](0005-python-tooling.md) | uv, ruff and strict mypy for the Python toolchain | Accepted |
| [0006](0006-row-level-security.md) | Tenant isolation and document ACL with Postgres Row-Level Security | Accepted |
| [0007](0007-ingestion-pipeline.md) | Two-phase, idempotent, queue-driven ingestion; direct parsing libraries | Accepted (amends 0003) |
| [0008](0008-retrieval.md) | Local embeddings, per-model HNSW indexes, hybrid search with RRF and reranking | Accepted |
| [0009](0009-grounded-answers.md) | Grounded answers with Claude's native citations; grounding rules enforced in code | Accepted |
| [0010](0010-web-client.md) | React SPA on the API's origin; types generated from OpenAPI | Accepted |
| [0011](0011-observability.md) | Request IDs, structured access logs, Prometheus metrics with cost per tenant | Accepted |
| [0012](0012-local-generation.md) | Three answer generators: extractive (default), local LLM via Ollama, Claude | Accepted (amends 0009) |
| [0013](0013-answer-evaluation.md) | Deterministic answer metrics and a red-team suite instead of a paid LLM judge | Accepted |
| [0014](0014-pipeline-versioning.md) | Version the ingestion pipeline; re-process stale documents, keeping identical chunks | Accepted (amends 0007) |
| [0015](0015-retrieval-latency.md) | Profile first: fix reranker padding and generic plans (2–2.8× faster retrieval), no C++ rewrite | Accepted (amends 0008) |
