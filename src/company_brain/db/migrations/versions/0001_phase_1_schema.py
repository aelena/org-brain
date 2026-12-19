"""Phase 1 schema: brains, sources, source items, episodes, chunks and jobs.

Revision ID: 0001
Revises:
Create Date: 2026-12-19 14:02:21.959894
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "brains",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("pack_ref", sa.Text(), nullable=False, comment="pack@version, pinned"),
        sa.Column(
            "language",
            sa.Text(),
            server_default="simple",
            nullable=False,
            comment="Postgres FTS configuration",
        ),
        sa.Column(
            "access",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("state", sa.Text(), server_default="active", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("state IN ('active', 'archived')", name=op.f("ck_brains_state")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_brains")),
    )
    op.create_table(
        "jobs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("brain_id", sa.Text(), nullable=True),
        sa.Column(
            "dedupe_key", sa.Text(), nullable=True, comment="at most one queued or running job per key"
        ),
        sa.Column(
            "params",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("status", sa.Text(), server_default="queued", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="5", nullable=False),
        sa.Column("run_after", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("locked_by", sa.Text(), nullable=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("status IN ('queued', 'running', 'done', 'error')", name=op.f("ck_jobs_status")),
        sa.ForeignKeyConstraint(["brain_id"], ["brains.id"], name=op.f("fk_jobs_brain_id_brains")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_jobs")),
    )
    op.create_index(
        "ix_jobs_queued", "jobs", ["run_after"], unique=False, postgresql_where=sa.text("status = 'queued'")
    )
    op.create_index(
        "uq_jobs_dedupe_key_open",
        "jobs",
        ["dedupe_key"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.create_table(
        "sources",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("brain_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False, comment="upload, sharepoint, outlook..."),
        sa.Column(
            "target",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "filters",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("state", sa.Text(), server_default="enabled", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("state IN ('enabled', 'disabled')", name=op.f("ck_sources_state")),
        sa.ForeignKeyConstraint(["brain_id"], ["brains.id"], name=op.f("fk_sources_brain_id_brains")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sources")),
    )
    op.create_index(op.f("ix_sources_brain_id"), "sources", ["brain_id"], unique=False)
    op.create_table(
        "source_items",
        sa.Column("id", sa.Text(), nullable=False, comment="derived from source and origin id"),
        sa.Column("source_id", sa.Text(), nullable=False),
        sa.Column("brain_id", sa.Text(), nullable=False),
        sa.Column("origin_id", sa.Text(), nullable=False, comment="id of the document at the origin"),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("mime_type", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("etag", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.Text(), nullable=True, comment="sha256 of the original bytes"),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("modified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("blob_key", sa.Text(), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "acl",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("parser_name", sa.Text(), nullable=True),
        sa.Column("parser_version", sa.Text(), nullable=True),
        sa.Column("section_scheme", sa.Integer(), nullable=True),
        sa.Column("fallback_reason", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), server_default="active", nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("state IN ('active', 'removed')", name=op.f("ck_source_items_state")),
        sa.ForeignKeyConstraint(["brain_id"], ["brains.id"], name=op.f("fk_source_items_brain_id_brains")),
        sa.ForeignKeyConstraint(
            ["source_id"], ["sources.id"], name=op.f("fk_source_items_source_id_sources")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_items")),
        sa.UniqueConstraint("source_id", "origin_id", name=op.f("uq_source_items_source_id_origin_id")),
    )
    op.create_index(op.f("ix_source_items_brain_id"), "source_items", ["brain_id"], unique=False)
    op.create_table(
        "episodes",
        sa.Column(
            "id", sa.Text(), nullable=False, comment="hash of item, parser, scheme, section key and content"
        ),
        sa.Column("brain_id", sa.Text(), nullable=False),
        sa.Column("item_id", sa.Text(), nullable=False),
        sa.Column("section_key", sa.Text(), nullable=False),
        sa.Column(
            "heading_path",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False, comment="position in the document"),
        sa.Column("markdown", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("time_source", sa.Text(), server_default="document_date", nullable=False),
        sa.Column("parser_name", sa.Text(), nullable=False),
        sa.Column("parser_version", sa.Text(), nullable=False),
        sa.Column("section_scheme", sa.Integer(), nullable=False),
        sa.Column("state", sa.Text(), server_default="active", nullable=False),
        sa.Column("duplicate_of", sa.Text(), nullable=True),
        sa.Column(
            "state_changed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("state IN ('active', 'superseded', 'removed')", name=op.f("ck_episodes_state")),
        sa.CheckConstraint(
            "duplicate_of IS NULL OR duplicate_of <> id", name=op.f("ck_episodes_not_self_duplicate")
        ),
        sa.ForeignKeyConstraint(["brain_id"], ["brains.id"], name=op.f("fk_episodes_brain_id_brains")),
        sa.ForeignKeyConstraint(
            ["duplicate_of"], ["episodes.id"], name=op.f("fk_episodes_duplicate_of_episodes")
        ),
        sa.ForeignKeyConstraint(
            ["item_id"], ["source_items.id"], name=op.f("fk_episodes_item_id_source_items")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_episodes")),
    )
    op.create_index(
        "ix_episodes_brain_id_content_hash_active",
        "episodes",
        ["brain_id", "content_hash"],
        unique=False,
        postgresql_where=sa.text("state = 'active'"),
    )
    op.create_index("ix_episodes_item_id_state", "episodes", ["item_id", "state"], unique=False)
    op.create_table(
        "chunks",
        sa.Column("id", sa.Text(), nullable=False, comment="episode id and ordinal"),
        sa.Column("episode_id", sa.Text(), nullable=False),
        sa.Column("brain_id", sa.Text(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("context", sa.Text(), nullable=True, comment="context sentence, written by a model later"),
        sa.Column("ts_config", sa.Text(), nullable=False, comment="FTS configuration used for tsv"),
        sa.Column("tsv", postgresql.TSVECTOR(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["brain_id"], ["brains.id"], name=op.f("fk_chunks_brain_id_brains")),
        sa.ForeignKeyConstraint(
            ["episode_id"], ["episodes.id"], name=op.f("fk_chunks_episode_id_episodes"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chunks")),
        sa.UniqueConstraint("episode_id", "ordinal", name=op.f("uq_chunks_episode_id_ordinal")),
    )
    op.create_index("ix_chunks_brain_id", "chunks", ["brain_id"], unique=False)
    op.create_index("ix_chunks_tsv", "chunks", ["tsv"], unique=False, postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("ix_chunks_tsv", table_name="chunks", postgresql_using="gin")
    op.drop_index("ix_chunks_brain_id", table_name="chunks")
    op.drop_table("chunks")
    op.drop_index("ix_episodes_item_id_state", table_name="episodes")
    op.drop_index(
        "ix_episodes_brain_id_content_hash_active",
        table_name="episodes",
        postgresql_where=sa.text("state = 'active'"),
    )
    op.drop_table("episodes")
    op.drop_index(op.f("ix_source_items_brain_id"), table_name="source_items")
    op.drop_table("source_items")
    op.drop_index(op.f("ix_sources_brain_id"), table_name="sources")
    op.drop_table("sources")
    op.drop_index(
        "uq_jobs_dedupe_key_open",
        table_name="jobs",
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.drop_index("ix_jobs_queued", table_name="jobs", postgresql_where=sa.text("status = 'queued'"))
    op.drop_table("jobs")
    op.drop_table("brains")
