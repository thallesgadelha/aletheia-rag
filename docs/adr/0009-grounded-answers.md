# ADR-0009: Grounded answers — Claude with native citations, enforced in code

- **Status:** Accepted — one of three providers since [ADR-0012](0012-local-generation.md)
- **Date:** 2026-11-28

## Context

An answer is only useful here if every claim can be traced to a passage the user may read, and
if "I don't know" is preferred to a plausible guess. The pilot described in the problem statement
failed on exactly those two points (an invented policy; a security runbook shown to sales).

## Decision

**Model.** `claude-opus-5-5` through the official async `anthropic` SDK, streaming
(`client.beta.messages.stream`). Adaptive thinking is the model's default; `effort` (default
`medium`, configurable) is the depth/cost dial. Server-side refusal fallbacks are on
(`fallbacks="default"`), so a policy decline on the primary model is retried on its default
fallback model inside the same call.

**Citations API instead of "cite by id" prompting or JSON outputs.** Each retrieved chunk is a
plain-text `document` block with `citations.enabled`; title, path and section go in the
non-citable `context` field. The model returns `citations_delta` events whose `cited_text` is
guaranteed to be a span of the chunk, with character offsets we translate to the document's
normalized text — a citation the UI can highlight. (Citations are incompatible with structured
outputs; we don't need JSON — the citation stream *is* the structure. `cited_text` is not billed
as output.)

**Grounding rules, enforced in code** (`aletheia.answering.service`):

1. Retrieval runs under RLS; its transaction closes before the model is called.
2. No evidence → refuse without a model call.
3. The model answers `NO_ANSWER` when the documents don't contain the answer; a small gate holds
   streamed text back while it could still be that sentinel, so it never reaches the client.
4. **No source, no answer:** a reply with zero citations is replaced by the refusal.
5. "Not found" and "you may not read it" produce the same response — no existence oracle.

**Prompt injection.** Retrieved text travels only inside document blocks, never in the system
prompt or instruction text; the system prompt declares documents untrusted reference data;
uploaders can only share documents with their own groups (ADR-0007). Tests assert the structure
(injection text never lands in an instruction channel) and that restricted chunks never reach
the model at all.

**Offline generator.** `llm_provider=extractive` quotes the best-matching sentence with a real
citation and no API call — for demos, CI and development without credentials. It labels itself
`model: "extractive"` in usage.

**Prompt caching: not enabled, on purpose.** The only stable prefix is a short system prompt,
below the minimum cacheable size; the documents change with every question. Revisit if a large
stable preamble (e.g. a tenant glossary) is added.

## Consequences

- Answers stream with live citations (`POST /v1/ask/stream`, SSE) or return in one JSON body
  (`POST /v1/ask`), with token usage and cost per answer.
- Every test runs without paid calls (scripted generators; real SDK event types for the adapter).
  The behavioural evaluation (refusal accuracy, citation checks, adversarial injection) runs on
  the golden set for the free providers ([ADR-0013](0013-answer-evaluation.md)). Claude is left
  out on purpose because it is billed; the script refuses it without `--allow-cost`.
- Cost per answer is visible from day one; at `medium` effort, Opus 5.5 pricing is $4 / $20 per
  million input / output tokens.
