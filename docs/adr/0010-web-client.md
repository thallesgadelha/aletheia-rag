# ADR-0010: Web client — React SPA on the API's origin, types generated from OpenAPI

- **Status:** Accepted
- **Date:** 2026-11-28

## Context

The UI must make the product's two promises visible in seconds — *every claim has a source* and
*you only see what you may read* — and stay trivially in sync with the API.

## Decision

- **Vite + React + TypeScript + Tailwind**, a static single-page app (no SSR: the API is FastAPI,
  and there is nothing to render server-side). TanStack Query for request state.
- **Same origin.** In development Vite proxies `/v1`; in Docker, nginx serves the bundle and
  proxies `/v1` and `/health` to the API (`proxy_buffering off` for Server-Sent Events). No CORS
  surface to configure or get wrong. `/metrics` is not routed publicly.
- **Types generated from the API's OpenAPI schema** (`make openapi`). CI regenerates them and fails
  if the committed types differ, so a backend change cannot silently break the client.
- **Streaming over `fetch`**: `EventSource` only supports GET, and `/v1/ask/stream` is a POST.
  A small parser handles messages split across network chunks (unit-tested).
- **Citations are first-class UI**: numbered markers placed after the text they support; the
  sources panel shows the chunk with the exact cited span highlighted (offsets come from the API).
  The `done` event is authoritative — a non-grounded reply replaces streamed text.
- **Persona switcher (development only)**: `GET /v1/dev/identities` lists tenants and users when
  dev authentication is on, and 404s otherwise. It is what makes the access-control demo possible:
  ask the same question as Engineering and as Sales.

## Visual language (v0.7.0)

A soft grey canvas with white surfaces floating on it, large radii and diffuse shadows; a floating
glass pill navbar with a gliding active-tab highlight; capsule inputs; a morphing gradient orb as
the "AI is working" mark; slow aurora light in the background; light, dark and system themes
(chosen before first paint, so no flash). Inspired by the component showcase at
[rewampui.com](https://www.rewampui.com/components) — the look, not the code: every component here
is written for this app with Tailwind, icons from `lucide-react`, Inter served locally (no font
CDN). Motion respects `prefers-reduced-motion`.

## Consequences

- The UI is a thin client: grounding, refusal and access control live in the API and are tested
  there; the client never decides what a user may see.
- Real authentication (OIDC, v2) replaces the persona switcher and the dev headers; the rest of
  the client does not change.
