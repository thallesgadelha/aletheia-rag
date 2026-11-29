# ADR-0015: Retrieval latency — profile first, fix the plan and the padding, not the language

- **Status:** Accepted
- **Date:** 2026-11-29
- **Amends:** [ADR-0008](0008-retrieval.md)

## Context

A question took about a second to retrieve (structure · hybrid · bge-small · rerank; p50
1,048 ms, p95 1,876 ms on the 90 answerable golden-set questions). One proposal was to rewrite
hot parts of the backend in C++. Before choosing a fix, the time was profiled per stage on the
real path (FastAPI code, asyncpg, Row-Level Security).

| Stage | Share | Runs in |
|---|---|---|
| Cross-encoder rerank | 62 % (p50 ~680 ms) | ONNX Runtime (C++) |
| Lexical search | 37 % (p50 ~300 ms) | Postgres (C) |
| Query embedding, vector search, hydration | ~1.5 % | ONNX Runtime, pgvector |
| Python: RRF, citation alignment, injection filter | < 0.5 % (~2 ms) | Python |

Ingestion is the same picture: parsing and chunking the 2,529 corpus files takes 6.6 s of
Python, and embedding them takes ~25 min in ONNX Runtime. Ollama generation (~31 s per answer)
runs in llama.cpp.

## Decision

**No C++ rewrite.** By Amdahl's law, making every line of Python free would save ~5 ms of
~1,050 ms. Native code would add build, packaging and memory-safety risk to a security-focused
service for no measurable gain. The slow parts were already native, and both were slow for
configuration reasons:

1. **Reranker: one pair per batch.** `rerank(batch_size=32)` padded the 20 pairs to the longest
   one. With `batch_size=1`, rerank p50 went from 637 to 264 ms and p95 from 1,152 to 321 ms,
   with **identical scores**. Larger batches, sorting by length, and thread counts were all
   measured and were slower. This is the same effect ADR-0008 found for embeddings.
2. **Lexical search: force custom plans.** asyncpg prepares each statement, and after five
   executions Postgres may switch to a generic plan. For the full-text query that plan measured
   2.3 times slower under `EXPLAIN ANALYZE`. The switch depends on the statement's cost
   history, so it is intermittent. The benchmark matrix never hit it (lexical p50 ~70 ms), but
   two profiling runs of the API path did (p50 280–300 ms, p95 ~1.1 s). `SET LOCAL
   plan_cache_mode = force_custom_plan` next to the query removes the variance: p50 73–84 ms
   in every run since, with **identical results**. Inlining the strategy as a literal measured
   the same.

Together, on the shipped configuration (structure · hybrid · bge-small · rerank), with the same
chunks in the same order:

| Run | p50 before → after | p95 before → after |
|---|---|---|
| API-path profile | 1,048 → 379–429 ms | 1,876 → 667–704 ms |
| Benchmark matrix ([BENCHMARKS.md](../../BENCHMARKS.md)) | 804 → 368 ms | 1,317 → 667 ms |

Every rerank configuration in the matrix got about twice as fast. Recall, MRR and nDCG are
identical in all 21 configurations.

## Measured and not adopted

- **Fewer rerank candidates.** With 10 / 15 / 20 / 30 candidates the numbers were Recall@10
  0.841 / 0.863 / 0.846 / 0.878 and MRR@10 0.821 / 0.801 / 0.802 / 0.814. Total p50 was 278 /
  319 / 379 / 507 ms. With 90 questions one item moves recall by 1.1 points, so these
  differences are noise. The default stays at 20; 10 is a valid speed setting (about 100 ms
  less), since reranking 10 can only reorder, never add, candidates.
- **A GIN index per strategy.** Under RLS the planner never uses the GIN index on
  `search_vector`. `@@` is not *leakproof*, so Postgres must apply the policy before it, and
  matching runs on every chunk of the tenant's strategy (~36k rows here, ~50 ms warm). Marking
  the operator leakproof needs a superuser and a change to Postgres' catalog, which is not
  acceptable for a tenant-isolation boundary and is unavailable on managed Postgres.

## Consequences

- Retrieval answers in about 0.4 s on a CPU laptop; ranking quality is unchanged. The
  reranker is still 70 % of it, and that is now the model's own cost: the next step would be a
  GPU or a smaller cross-encoder, measured against MRR.
- **Lexical cost grows linearly with a tenant's chunks.** It is fine at this corpus size (~80k
  chunks, three strategies). Somewhere past a few hundred thousand chunks per tenant, the fix is
  structural: a dedicated BM25 index outside RLS, filtered by the same ACL. A faster language
  is not the fix. The existing GIN index (22 MB) is unused by the reader path; it is kept for
  that future index and for owner-side maintenance queries.
- Native code stays an option for a future CPU-bound Python hot spot (an NLI check, say). The
  bar is the same as here: a profile showing the Python share first. A native library, or Rust
  via PyO3, comes before hand-written C++.
