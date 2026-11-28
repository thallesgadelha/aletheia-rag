# ADR-0003: Implement the retrieval layer in-house; LlamaIndex for parsing only

- **Status:** Accepted — parsing libraries amended by [ADR-0007](0007-ingestion-pipeline.md)
- **Date:** 2026-11-28

## Context

Frameworks like LlamaIndex can provide chunking, hybrid retrieval and reranking in a few lines.
That speeds up a prototype but hides the decisions this project exists to make and measure, and
it couples permission filtering to framework internals.

## Decision

- **In-house:** chunking strategies, lexical search (Postgres full-text), vector search (pgvector),
  Reciprocal Rank Fusion, reranker integration, ACL filtering, citation assembly.
- **Libraries:** document parsing/loading (LlamaIndex readers, Docling where useful) and evaluation
  metrics (Ragas). These are commodity and well-tested.

## Consequences

- More code to own (estimated a few hundred lines for retrieval), but every knob is visible,
  testable and benchmarkable.
- ACL filtering happens in SQL before ranking, which is easier to reason about and to audit.
- The retrieval package is reusable by later portfolio projects (support agent, SRE copilot,
  compliance) without dragging a framework along.
