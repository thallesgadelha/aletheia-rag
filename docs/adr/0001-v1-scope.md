# ADR-0001: Scope v1 to uploads, ACL-aware hybrid retrieval and evaluation

- **Status:** Accepted
- **Date:** 2026-11-28

## Context

The original feature list includes connectors (Google Drive, Notion), multi-tenancy, async
ingestion, hybrid search, reranking, citations, automated evaluation and cost monitoring — too much
for four part-time weeks if everything is done well. A portfolio project is judged by depth and
evidence, not by feature count.

## Decision

v1 delivers one complete vertical slice: **upload → async ingestion → permission-aware hybrid
retrieval → cited answer or refusal → measured quality**. Connectors, SSO, semantic cache and
Terraform move to v2. The full split is in [problem-statement.md](../product/problem-statement.md#scope).

Multi-tenancy and document ACL stay in v1 and are modelled from the first migration: adding them
later would touch every table and every query.

## Consequences

- The demo uses uploaded files and the fetched handbook, not live connectors.
- The ingestion pipeline is designed around a `Source` interface so connectors plug in later
  without changing chunking or indexing.
- Every week ends with something measurable, so the project is presentable at any point.
