"""Phase 1 schema: the primary record of a brain.

SQLAlchemy Core tables, not ORM classes: the code reads and writes rows with
explicit statements. Alembic migrations under ``migrations/`` create them; a
test compares both so they never drift.

Identifiers are text and chosen by the system (``br_...``, ``src_...``) or
derived deterministically (items and episodes), so repeating an ingestion
writes the same rows. One organisation per deployment (D-19): no tenant column.
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Table,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

__all__ = [
    "BRAIN_STATES",
    "EPISODE_STATES",
    "INDEX_STATUSES",
    "ITEM_STATES",
    "JOB_STATUSES",
    "SOURCE_STATES",
    "brains",
    "chunks",
    "episodes",
    "jobs",
    "metadata",
    "source_items",
    "sources",
]

metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        "uq": "uq_%(table_name)s_%(column_0_N_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)

BRAIN_STATES = ("active", "archived")
SOURCE_STATES = ("enabled", "disabled")
ITEM_STATES = ("active", "removed")
EPISODE_STATES = ("active", "superseded", "removed")
JOB_STATUSES = ("queued", "running", "done", "error")
INDEX_STATUSES = ("pending", "done", "skipped")
"""State of each index derived from an episode: a retry resumes where it stopped."""


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _timestamps() -> list[Column[object]]:
    return [
        Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
        Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    ]


brains = Table(
    "brains",
    metadata,
    Column("id", Text, primary_key=True),
    Column("name", Text, nullable=False),
    Column("description", Text, nullable=False, server_default=""),
    Column("pack_ref", Text, nullable=False, comment="pack@version, pinned"),
    Column("language", Text, nullable=False, server_default="simple", comment="Postgres FTS configuration"),
    Column("access", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("state", Text, nullable=False, server_default="active"),
    *_timestamps(),
    CheckConstraint(_in("state", BRAIN_STATES), name="state"),
)

sources = Table(
    "sources",
    metadata,
    Column("id", Text, primary_key=True),
    Column("brain_id", Text, ForeignKey("brains.id"), nullable=False, index=True),
    Column("name", Text, nullable=False),
    Column("type", Text, nullable=False, comment="upload, sharepoint, outlook..."),
    Column("target", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("filters", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("state", Text, nullable=False, server_default="enabled"),
    *_timestamps(),
    CheckConstraint(_in("state", SOURCE_STATES), name="state"),
)

source_items = Table(
    "source_items",
    metadata,
    Column("id", Text, primary_key=True, comment="derived from source and origin id"),
    Column("source_id", Text, ForeignKey("sources.id"), nullable=False),
    Column("brain_id", Text, ForeignKey("brains.id"), nullable=False, index=True),
    Column("origin_id", Text, nullable=False, comment="id of the document at the origin"),
    Column("name", Text, nullable=False),
    Column("mime_type", Text, nullable=False),
    Column("url", Text),
    Column("etag", Text),
    Column("content_hash", Text, comment="sha256 of the original bytes"),
    Column("size_bytes", BigInteger),
    Column("modified_at", DateTime(timezone=True)),
    Column("blob_key", Text),
    Column("metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("acl", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("parser_name", Text),
    Column("parser_version", Text),
    Column("section_scheme", Integer),
    Column("fallback_reason", Text),
    Column("state", Text, nullable=False, server_default="active"),
    Column("ingested_at", DateTime(timezone=True)),
    *_timestamps(),
    UniqueConstraint("source_id", "origin_id"),
    CheckConstraint(_in("state", ITEM_STATES), name="state"),
)

episodes = Table(
    "episodes",
    metadata,
    Column("id", Text, primary_key=True, comment="hash of item, parser, scheme, section key and content"),
    Column("brain_id", Text, ForeignKey("brains.id"), nullable=False),
    Column("item_id", Text, ForeignKey("source_items.id"), nullable=False),
    Column("section_key", Text, nullable=False),
    Column("heading_path", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("ordinal", Integer, nullable=False, comment="position in the document"),
    Column("markdown", Text, nullable=False),
    Column("content_hash", Text, nullable=False),
    Column("occurred_at", DateTime(timezone=True)),
    Column("time_source", Text, nullable=False, server_default="document_date"),
    Column("parser_name", Text, nullable=False),
    Column("parser_version", Text, nullable=False),
    Column("section_scheme", Integer, nullable=False),
    Column("state", Text, nullable=False, server_default="active"),
    Column("duplicate_of", Text, ForeignKey("episodes.id")),
    Column("state_changed_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("chunks_status", Text, nullable=False, server_default="pending"),
    Column("graph_status", Text, nullable=False, server_default="pending"),
    *_timestamps(),
    CheckConstraint(_in("state", EPISODE_STATES), name="state"),
    CheckConstraint(_in("chunks_status", INDEX_STATUSES), name="chunks_status"),
    CheckConstraint(_in("graph_status", INDEX_STATUSES), name="graph_status"),
    CheckConstraint("duplicate_of IS NULL OR duplicate_of <> id", name="not_self_duplicate"),
    Index("ix_episodes_item_id_state", "item_id", "state"),
    Index("ix_episodes_duplicate_of", "duplicate_of", postgresql_where=text("duplicate_of IS NOT NULL")),
    Index(
        "ix_episodes_brain_id_content_hash_active",
        "brain_id",
        "content_hash",
        postgresql_where=text("state = 'active'"),
    ),
)

chunks = Table(
    "chunks",
    metadata,
    Column("id", Text, primary_key=True, comment="episode id and ordinal"),
    Column("episode_id", Text, ForeignKey("episodes.id", ondelete="CASCADE"), nullable=False),
    Column("brain_id", Text, ForeignKey("brains.id"), nullable=False),
    Column("ordinal", Integer, nullable=False),
    Column("text", Text, nullable=False),
    Column("context", Text, comment="context sentence, written by a model later"),
    Column("ts_config", Text, nullable=False, comment="FTS configuration used for tsv"),
    Column("tsv", TSVECTOR, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    UniqueConstraint("episode_id", "ordinal"),
    Index("ix_chunks_tsv", "tsv", postgresql_using="gin"),
    Index("ix_chunks_brain_id", "brain_id"),
)

jobs = Table(
    "jobs",
    metadata,
    Column("id", BigInteger, primary_key=True, autoincrement=True),
    Column("kind", Text, nullable=False),
    Column("brain_id", Text, ForeignKey("brains.id")),
    Column("dedupe_key", Text, comment="at most one queued job per key; one may run meanwhile"),
    Column("params", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("status", Text, nullable=False, server_default="queued"),
    Column("attempts", Integer, nullable=False, server_default="0"),
    Column("max_attempts", Integer, nullable=False, server_default="5"),
    Column("run_after", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("locked_by", Text),
    Column("locked_at", DateTime(timezone=True)),
    Column("result", JSONB),
    Column("error", Text),
    Column("finished_at", DateTime(timezone=True)),
    *_timestamps(),
    CheckConstraint(_in("status", JOB_STATUSES), name="status"),
    Index("ix_jobs_queued", "run_after", postgresql_where=text("status = 'queued'")),
    Index(
        "uq_jobs_dedupe_key_queued",
        "dedupe_key",
        unique=True,
        postgresql_where=text("status = 'queued'"),
    ),
    Index("ix_jobs_running_locked_at", "locked_at", postgresql_where=text("status = 'running'")),
)
