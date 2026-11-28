"""Database roles and Row-Level Security.

Two NOLOGIN roles, assumed per transaction with ``SET LOCAL ROLE`` (ADR-0006):

* ``aletheia_ingest`` — ingestion and admin work inside ONE tenant: full CRUD, tenant-scoped.
* ``aletheia_reader`` — question answering for ONE user: read-only, and documents/chunks are
  visible only when one of the user's groups is on the document's ACL.

Context comes from two transaction-local settings, ``app.tenant_id`` and ``app.user_id``.
Missing context resolves to NULL, and ``x = NULL`` is never true: the policies fail closed.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-28
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

READER = "aletheia_reader"
INGEST = "aletheia_ingest"

TENANT_TABLES = ("groups", "users", "group_memberships", "documents", "document_acl", "chunks")

# The ACL check shared by the reader policies on documents and chunks: some group on the
# document's ACL has the current user as a member.
_READABLE_BY_CURRENT_USER = """
    EXISTS (
        SELECT 1
        FROM document_acl a
        JOIN group_memberships m
          ON m.tenant_id = a.tenant_id AND m.group_id = a.group_id
        WHERE a.document_id = {document_id}
          AND m.user_id = app_current_user_id()
    )
"""


def upgrade() -> None:
    # Roles are cluster-wide: create them only if another database has not already.
    op.execute(f"""
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{READER}') THEN
                CREATE ROLE {READER} NOLOGIN;
            END IF;
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{INGEST}') THEN
                CREATE ROLE {INGEST} NOLOGIN;
            END IF;
        END
        $$;
    """)
    # The login role the application uses must be a member to SET ROLE into them.
    op.execute(f"GRANT {READER}, {INGEST} TO CURRENT_USER")

    # Context accessors. STABLE so the planner evaluates them once per statement.
    # (One statement per execute: asyncpg prepares each command.)
    for name, setting in (
        ("app_current_tenant_id", "app.tenant_id"),
        ("app_current_user_id", "app.user_id"),
    ):
        op.execute(f"""
            CREATE FUNCTION {name}() RETURNS uuid
            LANGUAGE sql STABLE PARALLEL SAFE
            AS $$ SELECT NULLIF(current_setting('{setting}', true), '')::uuid $$
        """)

    # Privileges: least privilege per role.
    op.execute(f"GRANT USAGE ON SCHEMA public TO {READER}, {INGEST}")
    op.execute(
        "GRANT EXECUTE ON FUNCTION app_current_tenant_id(), app_current_user_id() "
        f"TO {READER}, {INGEST}"
    )
    op.execute(f"GRANT SELECT ON tenants TO {READER}, {INGEST}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {', '.join(TENANT_TABLES)} TO {INGEST}")
    op.execute(
        f"GRANT SELECT ON groups, group_memberships, documents, document_acl, chunks TO {READER}"
    )

    # Row-Level Security.
    for table in ("tenants", *TENANT_TABLES):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")

    op.execute(f"""
        CREATE POLICY tenant_self ON tenants
            FOR SELECT TO {READER}, {INGEST}
            USING (id = app_current_tenant_id())
    """)

    for table in TENANT_TABLES:
        op.execute(f"""
            CREATE POLICY ingest_tenant_isolation ON {table}
                FOR ALL TO {INGEST}
                USING (tenant_id = app_current_tenant_id())
                WITH CHECK (tenant_id = app_current_tenant_id())
        """)

    for table in ("groups", "group_memberships", "document_acl"):
        op.execute(f"""
            CREATE POLICY reader_tenant_isolation ON {table}
                FOR SELECT TO {READER}
                USING (tenant_id = app_current_tenant_id())
        """)

    op.execute(f"""
        CREATE POLICY reader_acl ON documents
            FOR SELECT TO {READER}
            USING (
                tenant_id = app_current_tenant_id()
                AND {_READABLE_BY_CURRENT_USER.format(document_id="documents.id")}
            )
    """)
    op.execute(f"""
        CREATE POLICY reader_acl ON chunks
            FOR SELECT TO {READER}
            USING (
                tenant_id = app_current_tenant_id()
                AND {_READABLE_BY_CURRENT_USER.format(document_id="chunks.document_id")}
            )
    """)


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS reader_acl ON chunks")
    op.execute("DROP POLICY IF EXISTS reader_acl ON documents")
    for table in ("groups", "group_memberships", "document_acl"):
        op.execute(f"DROP POLICY IF EXISTS reader_tenant_isolation ON {table}")
    for table in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS ingest_tenant_isolation ON {table}")
    op.execute("DROP POLICY IF EXISTS tenant_self ON tenants")
    for table in ("tenants", *TENANT_TABLES):
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")

    op.execute(f"REVOKE ALL ON tenants, {', '.join(TENANT_TABLES)} FROM {READER}, {INGEST}")
    op.execute("DROP FUNCTION IF EXISTS app_current_user_id()")
    op.execute("DROP FUNCTION IF EXISTS app_current_tenant_id()")
    op.execute(f"REVOKE USAGE ON SCHEMA public FROM {READER}, {INGEST}")

    # Another database on the same cluster (e.g. a test database) may still use the roles.
    op.execute(f"""
        DO $$
        BEGIN
            DROP ROLE IF EXISTS {READER};
            DROP ROLE IF EXISTS {INGEST};
        EXCEPTION WHEN dependent_objects_still_exist THEN
            RAISE NOTICE 'roles kept: still referenced by another database';
        END
        $$;
    """)
