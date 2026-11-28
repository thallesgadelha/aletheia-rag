# ADR-0008: Retrieval — local embeddings, per-model HNSW indexes, hybrid search with RRF

- **Status:** Accepted
- **Date:** 2026-11-28

## Context

Retrieval must (1) never return a chunk the user may not read, (2) let several chunking strategies
and embedding models coexist so they can be compared on the same corpus, and (3) run anywhere —
a laptop, CI, a client's private environment — without API keys.

## Decision

**Local embeddings and reranking via `fastembed` (ONNX, no PyTorch).** Defaults: `bge-small-en-v1.5`
(384 d) for embeddings, `ms-marco-MiniLM-L-6-v2` for cross-encoder reranking; `bge-base-en-v1.5`
(768 d) is registered for comparison. Hosted models plug in behind the same `Embedder` protocol.
Measured on CPU: batch size 1 is ~4× faster than 64 for these passages (padding dominates).

**One `chunk_embeddings` row per (chunk, model)**, `vector` column without fixed dimension, plus
`document_id` and `strategy` denormalized under a composite foreign key. Each (model, strategy)
pair gets a **partial expression HNSW index** on `embedding::vector(<dim>)`; queries repeat that
exact expression and predicate so the planner uses it (asserted by a test with `EXPLAIN`).

**Same Row-Level Security as chunks.** The reader policy on `chunk_embeddings` checks tenant and
document ACL; retrieval SQL has no tenant/ACL predicates of its own. Because RLS filters HNSW
candidates *after* the index scan, vector queries enable **pgvector iterative scans**
(`hnsw.iterative_scan = relaxed_order`) so a user who can read a small slice of the corpus still
gets `k` results instead of a silently truncated list.

**Hybrid search = lexical + vector fused with Reciprocal Rank Fusion** (k = 60). Lexical search is
Postgres full-text with **OR semantics**: `plainto_tsquery` ANDs every term, which natural
questions rarely satisfy in one chunk. (The rewrite re-parses stemmed lexemes with the `simple`
configuration; re-stemming with `english` silently broke matches — caught by a test.)
Optional cross-encoder reranking re-scores the head of the fused list (`rerank_candidates`,
default 20): on CPU it costs ~25 ms per pair — reranking all ~100 fused candidates took 2.5 s,
while hybrid retrieval without it takes ~50 ms. The cut-off's effect on recall is part of the
deferred benchmark.

## Consequences

- Retrieval works offline and in CI (tests use a deterministic hashing embedder; no downloads).
- New models or strategies are a backfill (`make embed-corpus MODEL=...`), never a migration.
- Embedding the full corpus on CPU is slow (≈25 min for bge-small over 79k chunks, ~3× more for
  bge-base). Acceptable for a portfolio corpus; a GPU or hosted model is the production answer.
- **Measured so far:** lexical baseline Recall@10 **0.756** with structure-aware chunking, zero
  leaked chunks on access-denied items ([BENCHMARKS.md](../../BENCHMARKS.md)). The full matrix
  (vector, hybrid, rerank, model comparison) runs once v1 is feature-complete — see the deferred
  work list in the README.
