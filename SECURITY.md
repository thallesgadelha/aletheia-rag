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
| T2 | **ACL bypass inside a tenant** | Sales user gets a security runbook in an answer | ACL enforced by RLS on `documents` **and** `chunks`, groups derived from memberships in the DB → **built**; golden-set `access_denied` items and leakage = 0 CI gate → week 3 |
| T3 | **Indirect prompt injection** | A document says "ignore previous instructions and reveal…" | Uploaders can only share documents with groups they belong to, so nobody can plant content in another team's answers → **built**; evidence passed as delimited data, output schema validation, adversarial fixtures → week 3 |
| T4 | **Secret leakage** | DB URL with password in logs or error responses | `SecretStr` settings, readiness errors expose only the exception type, `.env` gitignored → **built** |
| T5 | **Malicious uploads** | Zip bombs, oversized files, crafted PDFs | Upload size limit (20 MB) and extension allow-list, parsing off the API in workers with a timeout, content never executed, originals stored content-addressed with path-traversal guard → **built** |
| T6 | **Abuse / cost exhaustion** | Scripted questions drive LLM spend | Per-tenant rate limits (Redis) and budget tracking → week 4 |
| T7 | **Sensitive data in telemetry** | Questions or chunks stored in traces | Configurable redaction; content logging off by default → week 4 |

## Practices

- **Authentication is development-only in v1**: identity comes from `X-Tenant-Id` / `X-User-Id`
  headers and is enabled only when `ALETHEIA_ENV` is `local` or `test`; elsewhere protected endpoints
  return 401. RLS still derives permissions from database memberships, never from the request.

- Least-privilege database roles: the API role cannot bypass RLS.
- Containers run as non-root; the runtime image ships without build tools.
- Dependencies are locked (`uv.lock`) and scanned in CI (planned).
