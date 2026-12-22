"""What every file-based connector does the same way.

Check that a source can take documents, check a file against the source's
filters, record a document (blob first, then the item, then one
``ingest_item`` job) and mark one removed. Upload and folder sources differ
only in where the bytes and the document's identity come from.
"""

from __future__ import annotations

import hashlib
import mimetypes
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any, Literal

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from company_brain.blobs import BlobStore, blob_key
from company_brain.db.tables import brains, source_items, sources
from company_brain.errors import RejectedError
from company_brain.jobs import enqueue

__all__ = [
    "MIME_TYPES",
    "ItemResult",
    "SourceRow",
    "check_file",
    "item_id",
    "load_source",
    "mark_removed",
    "store_item",
]

MIME_TYPES = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
    ".html": "text/html",
    ".htm": "text/html",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
"""Fixed, not read from the operating system, whose tables differ between machines."""

Status = Literal["queued", "unchanged", "already_queued", "not_found"]


@dataclass(frozen=True)
class ItemResult:
    item_id: str
    name: str
    status: Status
    job_id: int | None = None


@dataclass(frozen=True)
class SourceRow:
    id: str
    brain_id: str
    type: str
    target: dict[str, Any]
    filters: dict[str, Any]


def item_id(source_id: str, origin_id: str) -> str:
    raw = f"{source_id}\x1f{origin_id}"
    return "it_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


async def load_source(conn: AsyncConnection, brain_id: str, source_id: str, source_type: str) -> SourceRow:
    """The source, if it is of this type, enabled, and its brain active; else ``RejectedError``."""
    row = (
        await conn.execute(
            select(
                sources.c.type,
                sources.c.state,
                sources.c.target,
                sources.c.filters,
                brains.c.state.label("brain_state"),
            )
            .join(brains, brains.c.id == sources.c.brain_id)
            .where(sources.c.id == source_id, sources.c.brain_id == brain_id)
        )
    ).first()
    if row is None:
        raise RejectedError("unknown_source", f"brain {brain_id} has no source {source_id}")
    if row.type != source_type:
        raise RejectedError(
            "wrong_source_type", f"source {source_id} is of type {row.type}, not {source_type}"
        )
    if row.brain_state != "active":
        raise RejectedError("brain_archived", f"brain {brain_id} is archived")
    if row.state != "enabled":
        raise RejectedError("source_disabled", f"source {source_id} is disabled")
    return SourceRow(source_id, brain_id, row.type, dict(row.target), dict(row.filters))


def check_file(name: str, size: int, filters: dict[str, Any]) -> tuple[str, str]:
    """The file's suffix and MIME type, or ``RejectedError`` if the filters refuse it."""
    suffix = PurePath(name).suffix.lower()
    allowed = filters.get("extensions") or []
    if allowed and suffix not in allowed:
        raise RejectedError(
            "unsupported_extension", f"{name}: {suffix or 'no extension'} is not in {allowed}"
        )
    mime = MIME_TYPES.get(suffix) or mimetypes.guess_type(name)[0]
    if mime is None:
        raise RejectedError("unsupported_extension", f"{name}: unknown file type")
    limit_mb = float(filters.get("max_file_size_mb", 25))
    if size > limit_mb * 1024 * 1024:
        raise RejectedError("file_too_large", f"{name}: {size / 1024 / 1024:.1f} MB is over {limit_mb:g} MB")
    if size == 0:
        raise RejectedError("empty_file", f"{name} is empty")
    return suffix, mime


async def store_item(
    conn: AsyncConnection,
    blobs: BlobStore,
    source: SourceRow,
    *,
    origin_id: str,
    name: str,
    content: bytes,
    etag: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> ItemResult:
    """Record one document and queue its ingestion, in the caller's transaction.

    Identical bytes already ingested since their last change are ``unchanged``
    and queue nothing (the etag is still refreshed); otherwise storing them
    again is a retry.
    """
    suffix, mime = check_file(name, len(content), source.filters)
    digest = hashlib.sha256(content).hexdigest()
    iid = item_id(source.id, origin_id)

    current = (
        await conn.execute(
            select(
                source_items.c.content_hash,
                source_items.c.state,
                source_items.c.modified_at,
                source_items.c.ingested_at,
                source_items.c.etag,
            ).where(source_items.c.id == iid)
        )
    ).first()
    if (
        current is not None
        and current.content_hash == digest
        and current.state == "active"
        and current.ingested_at is not None
        and current.ingested_at >= current.modified_at
    ):
        if etag is not None and current.etag != etag:
            await conn.execute(update(source_items).where(source_items.c.id == iid).values(etag=etag))
        return ItemResult(iid, name, "unchanged")

    key = blob_key(source.brain_id, source.id, digest, suffix)
    await blobs.put(key, content)
    values = {
        "source_id": source.id,
        "brain_id": source.brain_id,
        "origin_id": origin_id,
        "name": name,
        "mime_type": mime,
        "etag": etag,
        "content_hash": digest,
        "size_bytes": len(content),
        "modified_at": func.now(),
        "blob_key": key,
        "metadata": metadata or {},
        "state": "active",
    }
    stmt = pg_insert(source_items).values(id=iid, **values)
    await conn.execute(
        stmt.on_conflict_do_update(
            index_elements=[source_items.c.id], set_={**values, "updated_at": func.now()}
        )
    )
    job = await enqueue(conn, "ingest_item", {"item_id": iid}, brain_id=source.brain_id, dedupe_key=iid)
    return ItemResult(iid, name, "queued" if job else "already_queued", job)


async def mark_removed(conn: AsyncConnection, source: SourceRow, *, origin_id: str, name: str) -> ItemResult:
    """Take a document out of the brain. Its row stays, marked removed; the worker retires its episodes."""
    iid = item_id(source.id, origin_id)
    changed = await conn.scalar(
        update(source_items)
        .where(source_items.c.id == iid, source_items.c.state == "active")
        .values(state="removed", updated_at=func.now())
        .returning(source_items.c.id)
    )
    if changed is None:
        return ItemResult(iid, name, "not_found")
    job = await enqueue(conn, "ingest_item", {"item_id": iid}, brain_id=source.brain_id, dedupe_key=iid)
    return ItemResult(iid, name, "queued" if job else "already_queued", job)
