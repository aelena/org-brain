"""At most one queued job per key, so a new upload is not lost while a job runs.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-19 14:26:26.887934
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "jobs",
        "dedupe_key",
        existing_type=sa.TEXT(),
        comment="at most one queued job per key; one may run meanwhile",
        existing_comment="at most one queued or running job per key",
        existing_nullable=True,
    )
    op.drop_index(
        op.f("uq_jobs_dedupe_key_open"),
        table_name="jobs",
        postgresql_where="(status = ANY (ARRAY['queued'::text, 'running'::text]))",
    )
    op.create_index(
        "ix_jobs_running_locked_at",
        "jobs",
        ["locked_at"],
        unique=False,
        postgresql_where=sa.text("status = 'running'"),
    )
    op.create_index(
        "uq_jobs_dedupe_key_queued",
        "jobs",
        ["dedupe_key"],
        unique=True,
        postgresql_where=sa.text("status = 'queued'"),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_jobs_dedupe_key_queued", table_name="jobs", postgresql_where=sa.text("status = 'queued'")
    )
    op.drop_index(
        "ix_jobs_running_locked_at", table_name="jobs", postgresql_where=sa.text("status = 'running'")
    )
    op.create_index(
        op.f("uq_jobs_dedupe_key_open"),
        "jobs",
        ["dedupe_key"],
        unique=True,
        postgresql_where="(status = ANY (ARRAY['queued'::text, 'running'::text]))",
    )
    op.alter_column(
        "jobs",
        "dedupe_key",
        existing_type=sa.TEXT(),
        comment="at most one queued or running job per key",
        existing_comment="at most one queued job per key; one may run meanwhile",
        existing_nullable=True,
    )
