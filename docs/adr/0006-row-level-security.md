# ADR-0006: Enforce tenant isolation and document ACL with Postgres Row-Level Security

- **Status:** Accepted
- **Date:** 2026-11-28

## Context

Two failures must be impossible, not merely unlikely: a user seeing another tenant's data (T1),
and a user seeing a document none of their groups may read (T2). Filtering in application code
(`WHERE tenant_id = ...`) works until one query forgets it — and retrieval code will have many
hand-written SQL queries (full-text, vector, hybrid).

## Decision

**Isolation is enforced by the database, per transaction.**

1. **Two restricted roles** (`NOLOGIN`), assumed with `SET LOCAL ROLE` at the start of every unit
   of work through `aletheia.infra.tenancy`:

   | Role | Used by | Privileges | Policies |
   |---|---|---|---|
   | `aletheia_ingest` | ingestion, admin | CRUD on tenant tables | `tenant_id = current tenant` (USING and WITH CHECK) |
   | `aletheia_reader` | question answering | SELECT only | tenant **and** document ACL via group membership |

2. **Context in transaction-local settings** — `app.tenant_id`, `app.user_id` set with
   `set_config(..., true)`. They vanish at commit/rollback, so a pooled connection never carries one
   request's identity into the next. Missing context resolves to `NULL` and matches nothing:
   **fail closed**.

3. **The reader's groups are derived in the database**, from `group_memberships`, not passed in by
   the application. A caller can only claim a user id; it cannot claim group membership.

4. **The ACL policy is on `chunks` itself**, not only on `documents`. Retrieval queries read chunks
   directly; a join-only check would leak. A test queries chunks alone to keep this honest.

5. **Composite foreign keys** `(tenant_id, id)` make cross-tenant references unrepresentable —
   even for the owner role, even if application code is wrong.

6. The login role (table owner) is used only by migrations and seeding. Policies are not
   `FORCE`d so that owner-level maintenance stays possible; application code never runs as owner.

## Consequences

- Retrieval SQL can be written without tenant/ACL predicates and still be safe; adding them
  explicitly remains useful for the planner.
- **Performance risk with vector search:** RLS predicates are applied as filters, which can reduce
  recall of approximate (HNSW) index scans when most rows are filtered out. pgvector ≥ 0.8
  iterative scans mitigate this; the week-2 benchmark measures it (recall *with* ACL vs without).
- `SET ROLE` to a non-superuser role makes Postgres apply that role's privileges and policies,
  so RLS holds even when the login role is the owner (as in local Docker). The weak spot is a code
  path that skips `SET ROLE`. In production the API therefore logs in as a dedicated role that is
  a member of both roles but owns nothing, has no table privileges of its own, and is neither
  superuser nor `BYPASSRLS`: a forgotten `SET ROLE` then fails with "permission denied" instead of
  seeing everything.
- Verified by `tests/integration/test_tenancy.py` (15 cases) and a mutation check: removing the ACL
  clause from the chunks policy makes the suite fail.
