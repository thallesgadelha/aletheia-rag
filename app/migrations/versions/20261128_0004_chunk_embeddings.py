"""Chunk embeddings (one row per chunk and model), with Row-Level Security.

Vector indexes are per (model, strategy) and created by ``aletheia.retrieval.indexes`` when a
model is first backfilled, because dimensions depend on the model.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-28
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

READER = "aletheia_reader"
INGEST = "aletheia_ingest"


def upgrade() -> None:
    # Target of the composite foreign key below: an embedding's document_id and strategy
    # always match its chunk's.
    op.create_unique_constraint(
        op.f("uq_chunks_tenant_id_document_id_id_strategy"),
        "chunks",
        ["tenant_id", "document_id", "id", "strategy"],
    )
    op.create_table(
        "chunk_embeddings",
        sa.Column("chunk_id", sa.UUID(), nullable=False),
        sa.Column("model", sa.String(length=64), nullable=False),
        sa.Column("tenant_id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("strategy", sa.String(length=32), nullable=False),
        sa.Column("embedding", Vector(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "document_id", "chunk_id", "strategy"],
            ["chunks.tenant_id", "chunks.document_id", "chunks.id", "chunks.strategy"],
            name="fk_chunk_embeddings_chunk",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("chunk_id", "model", name=op.f("pk_chunk_embeddings")),
    )
    op.create_index("ix_chunk_embeddings_document_id", "chunk_embeddings", ["document_id"])

    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON chunk_embeddings TO {INGEST}")
    op.execute(f"GRANT SELECT ON chunk_embeddings TO {READER}")
    op.execute("ALTER TABLE chunk_embeddings ENABLE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY ingest_tenant_isolation ON chunk_embeddings
            FOR ALL TO {INGEST}
            USING (tenant_id = app_current_tenant_id())
            WITH CHECK (tenant_id = app_current_tenant_id())
    """)
    # Same rule as chunks: tenant, and some ACL group of the document has the user as a member.
    op.execute(f"""
        CREATE POLICY reader_acl ON chunk_embeddings
            FOR SELECT TO {READER}
            USING (
                tenant_id = app_current_tenant_id()
                AND EXISTS (
                    SELECT 1
                    FROM document_acl a
                    JOIN group_memberships m
                      ON m.tenant_id = a.tenant_id AND m.group_id = a.group_id
                    WHERE a.document_id = chunk_embeddings.document_id
                      AND m.user_id = app_current_user_id()
                )
            )
    """)


def downgrade() -> None:
    op.drop_table("chunk_embeddings")  # drops its policies, grants and per-model indexes too
    op.drop_constraint(
        op.f("uq_chunks_tenant_id_document_id_id_strategy"), "chunks", type_="unique"
    )
