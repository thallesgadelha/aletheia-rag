# ADR-0007: Ingestion pipeline — two-phase, idempotent, queue-driven

- **Status:** Accepted
- **Date:** 2026-11-28
- **Amends:** [ADR-0003](0003-own-retrieval-layer.md) (parsing libraries)

## Context

Uploads must return quickly, parsing is CPU-bound and fed untrusted files, and the same content
arrives again and again (re-uploads, connector re-syncs, duplicate queue deliveries). The week-2
benchmark also needs several chunking strategies side by side over the same corpus.

## Decision

**Two phases.**

1. *Register* (API, synchronous, cheap): validate type and ACL, store the original in a
   content-addressed blob store, upsert the document row and its ACL, publish a job.
2. *Process* (worker, asynchronous): parse, chunk with every strategy, replace the document's
   chunks in one transaction, mark it `ready`.

**Idempotency by content hash.** The job carries `(document_id, content_hash)`. The worker skips a
job whose hash no longer matches the document (*superseded*: a newer version was registered) and a
job for a document already `ready` (*duplicate delivery*). Re-registering identical bytes of a
`ready` or `failed` document is a no-op. Running the corpus loader twice writes nothing.

**Queue topology.** A durable quorum queue with a dead-letter exchange. Bad input (unparseable,
empty, timed out) is a *permanent* failure: the document is marked `failed` with the reason and
the message is acknowledged. Anything else (bug, outage) is rejected without requeue and lands in
the DLQ for inspection and replay — no hot retry loops.

**Publish after commit.** The job is published after the registration transaction commits, so the
worker always finds the row. If publishing fails, the document stays `pending` and re-uploading
retries it. A transactional outbox would close this gap fully; it is not worth it for v1.

**Parsing libraries (amends ADR-0003).** `pypdf`, `python-docx` and `beautifulsoup4` are used
directly behind `aletheia.ingestion.parsing`, instead of LlamaIndex readers. For the formats in
scope, the LlamaIndex readers wrap these same libraries while adding a large dependency tree.
Swapping in LlamaIndex or Docling later only touches the parser registry.

**Chunk sizing** uses a tokenizer-independent approximation (words and punctuation). Embedding
models tokenize differently; the benchmark records real token counts per model.

## Consequences

- Full GitLab Handbook subset (2,523 pages): first load ≈ 25 s on a laptop, re-run ≈ 6 s with
  zero writes; 46 pages have no extractable text and are recorded as `failed` with that reason.
- Three strategies coexist (`chunks.strategy`), ~79k chunks in total, so retrieval experiments
  never require re-ingestion.
- Originals are kept, so new parsers or strategies can be backfilled from the blob store.
