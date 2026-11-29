# Security

## Reporting

This is a portfolio project. If you find a vulnerability, please open a private security advisory
on GitHub rather than a public issue.

## Threat model (initial — refined as components land)

Assets: document content, the tenant/group boundary, credentials and API keys, the integrity of
answers.

| # | Threat | Example | Mitigation (planned → status) |
|---|---|---|---|
| T1 | **Cross-tenant data leak** | Query bug returns another tenant's chunks | Postgres RLS on every tenant table, composite `(tenant_id, id)` foreign keys, fail-closed context ([ADR-0006](docs/adr/0006-row-level-security.md)) → **built**, 15 integration tests |
| T2 | **ACL bypass inside a tenant** | Sales user gets a security runbook in an answer | ACL enforced by RLS on `documents` **and** `chunks`, groups derived from memberships in the DB → **built**; golden-set `access_denied` items measured end to end: retrieval leakage and answer leakage both 0 ([BENCHMARKS.md](BENCHMARKS.md)) → **built** |
| T3 | **Indirect prompt injection** | A document says "ignore previous instructions and reveal…" | Uploaders can only share documents with groups they belong to; retrieved text travels only in citable document blocks, never in instruction channels; the system prompt declares documents untrusted; uncited replies are never shown ([ADR-0009](docs/adr/0009-grounded-answers.md)); with a local model, sources are fenced and every `[n]` citation is verified against the cited text ([ADR-0012](docs/adr/0012-local-generation.md)) → **built**; sentences addressed to an AI assistant are never quoted or accepted as support, and are redacted before a local model reads its sources; an 8-probe red-team suite (indirect/direct injection, exfiltration, escalation, enumeration) runs on every push and against the local model ([ADR-0013](docs/adr/0013-answer-evaluation.md)) → **built** |
| T4 | **Secret leakage** | DB URL with password in logs or error responses | `SecretStr` settings, readiness errors expose only the exception type, `.env` gitignored → **built** |
| T5 | **Malicious uploads** | Zip bombs, oversized files, crafted PDFs | Upload size limit (20 MB) and extension allow-list, parsing off the API in workers with a timeout, content never executed, originals stored content-addressed with path-traversal guard → **built** |
| T6 | **Abuse / cost exhaustion** | Scripted questions drive LLM spend | Per-tenant rate limits (Redis) and budget tracking → week 4 |
| T7 | **Sensitive data in telemetry** | Questions or chunks stored in traces | Answer logs carry metadata only (status, token counts, cost, timings, question length) — never question or answer text → **built**; traces and redaction policy → week 4 |

## Practices

- `/metrics` (Prometheus) and `/v1/dev/identities` (persona switcher, dev auth only) are not
  public: nginx returns 404 for `/metrics`; the identities endpoint 404s outside `local`/`test`.
- Containers: the application code under `/app` is not writable by the app user; caches and
  model files live in volumes.

- **Authentication is development-only in v1**: identity comes from `X-Tenant-Id` / `X-User-Id`
  headers and is enabled only when `ALETHEIA_ENV` is `local` or `test`; elsewhere protected endpoints
  return 401. RLS still derives permissions from database memberships, never from the request.

- Least-privilege database roles: the API role cannot bypass RLS.
- Containers run as non-root; the runtime image ships without build tools.
- Dependencies are locked (`uv.lock`) and scanned in CI (planned).
