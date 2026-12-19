"""State of the indexes derived from each episode (chunks, graph), for retries.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-19 14:18:07.178574
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("episodes", sa.Column("chunks_status", sa.Text(), server_default="pending", nullable=False))
    op.add_column("episodes", sa.Column("graph_status", sa.Text(), server_default="pending", nullable=False))
    # Alembic does not autogenerate CHECK constraints: written by hand.
    op.create_check_constraint(
        op.f("ck_episodes_chunks_status"), "episodes", "chunks_status IN ('pending', 'done', 'skipped')"
    )
    op.create_check_constraint(
        op.f("ck_episodes_graph_status"), "episodes", "graph_status IN ('pending', 'done', 'skipped')"
    )
    op.create_index(
        "ix_episodes_duplicate_of",
        "episodes",
        ["duplicate_of"],
        unique=False,
        postgresql_where=sa.text("duplicate_of IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_episodes_duplicate_of",
        table_name="episodes",
        postgresql_where=sa.text("duplicate_of IS NOT NULL"),
    )
    op.drop_constraint(op.f("ck_episodes_graph_status"), "episodes", type_="check")
    op.drop_constraint(op.f("ck_episodes_chunks_status"), "episodes", type_="check")
    op.drop_column("episodes", "graph_status")
    op.drop_column("episodes", "chunks_status")
