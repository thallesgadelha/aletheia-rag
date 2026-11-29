"""Record which ingestion pipeline produced each document's chunks (ADR-0014).

Rows processed before versioning existed are stamped with the version that produced them —
parser 1, chunker 1, default chunking settings — so only real changes trigger re-processing.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

LEGACY = "parser-1.chunker-1.max-256.ov-32"


def upgrade() -> None:
    op.add_column("documents", sa.Column("pipeline", sa.String(length=64), nullable=True))
    stamp = sa.text("UPDATE documents SET pipeline = :v WHERE status IN ('ready', 'failed')")
    op.execute(stamp.bindparams(v=LEGACY))


def downgrade() -> None:
    op.drop_column("documents", "pipeline")
