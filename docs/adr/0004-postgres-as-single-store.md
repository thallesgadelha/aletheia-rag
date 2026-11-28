# ADR-0004: PostgreSQL + pgvector as the single store

- **Status:** Accepted
- **Date:** 2026-11-28

## Context

The system stores documents, chunks, embeddings, tenants, users, groups and ACLs. A dedicated vector
database (Qdrant, Weaviate) is an option, but then permissions and metadata live in two places and
must be kept consistent on every write and filter.

## Decision

Use PostgreSQL 17 with pgvector (HNSW indexes) for vectors **and** Postgres full-text search for the
lexical side. Tenant isolation and document ACL are enforced with Row-Level Security, so a query
that forgets a filter still cannot read another tenant's rows.

## Consequences

- One transactional store: a document and its chunks, vectors and ACL change atomically.
- Hybrid search is a single SQL round trip (two CTEs + fusion).
- At the corpus size here (~10⁵ chunks) pgvector is comfortably fast; if a later benchmark shows
  otherwise, a vector DB can be added behind the same retrieval interface.
- Postgres FTS is not true BM25; ParadeDB `pg_search` is a drop-in candidate if lexical recall
  turns out to be the bottleneck.
