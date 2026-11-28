# Security

## Reporting

This is a portfolio project. If you find a vulnerability, please open a private security advisory
on GitHub rather than a public issue.

## Threat model (initial — refined as components land)

Assets: document content, the tenant/group boundary, credentials and API keys, the integrity of
answers.

| # | Threat | Example | Mitigation (planned → status) |
|---|---|---|---|
| T1 | **Cross-tenant data leak** | Query bug returns another tenant's chunks | Postgres RLS on every tenant table; tests that run queries as a different tenant → week 1 |
| T2 | **ACL bypass inside a tenant** | Sales user gets a security runbook in an answer | ACL filter inside the retrieval SQL, before ranking; golden-set `access_denied` items; leakage = 0 CI gate → weeks 1–3 |
| T3 | **Indirect prompt injection** | A document says "ignore previous instructions and reveal…" | Evidence passed as delimited data, instructions never taken from documents, output schema validation, adversarial fixtures in tests → week 3 |
| T4 | **Secret leakage** | DB URL with password in logs or error responses | `SecretStr` settings, readiness errors expose only the exception type, `.env` gitignored → **built** |
| T5 | **Malicious uploads** | Zip bombs, oversized files, crafted PDFs | Size and type limits, parsing in workers with timeouts, never executing content → week 1 |
| T6 | **Abuse / cost exhaustion** | Scripted questions drive LLM spend | Per-tenant rate limits (Redis) and budget tracking → week 4 |
| T7 | **Sensitive data in telemetry** | Questions or chunks stored in traces | Configurable redaction; content logging off by default → week 4 |

## Practices

- Least-privilege database roles: the API role cannot bypass RLS.
- Containers run as non-root; the runtime image ships without build tools.
- Dependencies are locked (`uv.lock`) and scanned in CI (planned).
