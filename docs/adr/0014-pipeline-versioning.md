# ADR-0014: Version the ingestion pipeline; re-process stale documents cheaply

- **Status:** Accepted
- **Date:** 2026-11-29
- **Amends:** [ADR-0007](0007-ingestion-pipeline.md) (idempotency key)

## Context

Ingestion was idempotent on the content hash alone (ADR-0007): identical bytes were a no-op. So
a parser fix never reached existing documents. One corpus page kept the title
`Templates &amp; Tools`, and changing the chunk size would have left old chunks in place.

## Decision

- `PARSER_VERSION` and `CHUNKER_VERSION` are constants, bumped by any change that alters their
  output for existing input. `pipeline_version(config)` combines them with the chunking
  settings, for example `parser-2.chunker-1.max-256.ov-32`.
- `documents.pipeline` records the version that produced a document's chunks, or the failure.
  Migration 0005 stamps existing rows with the version that actually produced them.
- Registering identical bytes is a no-op only when the pipeline also matches. Otherwise the
  outcome is `reprocess`. The document **stays `ready` and keeps serving its old chunks** until
  the new ones commit, in the same transaction.
- **Re-processing that yields identical chunks keeps the rows and their embeddings.** Only the
  document's metadata (for example the title) is updated. A parser bump costs a parse per
  document, not a re-embedding of the corpus.
- A failure is recorded with its pipeline. The same bytes are not retried until the pipeline
  changes, at which point a newer parser may succeed.
- `make reprocess-stale` queues every stale document in every tenant for the worker. This is how
  uploaded files catch up after a deploy. `make ingest-corpus` does the same for the corpus.

## Consequences

- Measured on the corpus after the parser-2 bump: all 2,523 documents re-processed in about 45 s.
  Every one of the 2,477 ready documents kept its chunks and embeddings, the title was fixed, and
  the 46 empty pages failed again, now final for parser 2.
- Forgetting to bump a version is the failure mode. The constants sit next to the code they
  describe, and the comment on each lists what was bumped and why.
- Documents whose chunks do change are re-chunked whole, and the corpus loader leaves them to the
  embedding backfill. Chunk-level diffing was not needed: real parser changes touched titles, not
  text.
