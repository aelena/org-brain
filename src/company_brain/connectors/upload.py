"""Uploads: files a person gives a brain by hand, into a source of ``type: upload``.

The file name is the document's identity within its source: uploading the
same name again replaces the document (its changed sections are superseded),
and removing the name removes it. Identical bytes under the same name, once
ingested, change nothing and queue nothing; before that, uploading them again
is how a person retries a failed ingestion.

Each accepted upload stores the original in the blob store, records the item
and queues one ``ingest_item`` job; the worker does the rest.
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

__all__ = ["MIME_TYPES", "UploadResult", "item_id", "remove_upload", "upload"]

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


@dataclass(frozen=True)
class UploadResult:
    item_id: str
    name: str
    status: Literal["queued", "unchanged", "already_queued", "not_found"]
    job_id: int | None = None


def item_id(source_id: str, origin_id: str) -> str:
    raw = f"{source_id}\x1f{origin_id}"
    return "it_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _clean_name(filename: str) -> str:
    name = PurePath(filename.replace("\\", "/")).name.strip()
    if not name or name in {".", ".."}:
        raise RejectedError("invalid_name", f"not a file name: {filename!r}")
    return name


async def _upload_source(conn: AsyncConnection, brain_id: str, source_id: str) -> dict[str, Any]:
    row = (
        await conn.execute(
            select(sources.c.type, sources.c.state, sources.c.filters, brains.c.state.label("brain_state"))
            .join(brains, brains.c.id == sources.c.brain_id)
            .where(sources.c.id == source_id, sources.c.brain_id == brain_id)
        )
    ).first()
    if row is None:
        raise RejectedError("unknown_source", f"brain {brain_id} has no source {source_id}")
    if row.type != "upload":
        raise RejectedError("not_an_upload_source", f"source {source_id} is of type {row.type}, not upload")
    if row.brain_state != "active":
        raise RejectedError("brain_archived", f"brain {brain_id} is archived")
    if row.state != "enabled":
        raise RejectedError("source_disabled", f"source {source_id} is disabled")
    return dict(row.filters)


def _check_file(name: str, size: int, filters: dict[str, Any]) -> tuple[str, str]:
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


async def upload(
    conn: AsyncConnection,
    blobs: BlobStore,
    *,
    brain_id: str,
    source_id: str,
    filename: str,
    content: bytes,
) -> UploadResult:
    """Accept one file, in the caller's transaction. The blob is written first (content-addressed)."""
    name = _clean_name(filename)
    filters = await _upload_source(conn, brain_id, source_id)
    suffix, mime = _check_file(name, len(content), filters)
    digest = hashlib.sha256(content).hexdigest()
    iid = item_id(source_id, name)

    current = (
        await conn.execute(
            select(
                source_items.c.content_hash,
                source_items.c.state,
                source_items.c.modified_at,
                source_items.c.ingested_at,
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
        # Already in the brain as it is. Not yet ingested (or its job failed):
        # fall through and queue again, so uploading the same file is a retry.
        return UploadResult(iid, name, "unchanged")

    key = blob_key(brain_id, source_id, digest, suffix)
    await blobs.put(key, content)
    values = {
        "source_id": source_id,
        "brain_id": brain_id,
        "origin_id": name,
        "name": name,
        "mime_type": mime,
        "content_hash": digest,
        "size_bytes": len(content),
        "modified_at": func.now(),
        "blob_key": key,
        "state": "active",
    }
    stmt = pg_insert(source_items).values(id=iid, **values)
    await conn.execute(
        stmt.on_conflict_do_update(
            index_elements=[source_items.c.id], set_={**values, "updated_at": func.now()}
        )
    )
    job = await enqueue(conn, "ingest_item", {"item_id": iid}, brain_id=brain_id, dedupe_key=iid)
    return UploadResult(iid, name, "queued" if job else "already_queued", job)


async def remove_upload(
    conn: AsyncConnection, *, brain_id: str, source_id: str, filename: str
) -> UploadResult:
    """Take a document out of the brain. Its row stays, marked removed; the worker retires its episodes."""
    name = _clean_name(filename)
    await _upload_source(conn, brain_id, source_id)
    iid = item_id(source_id, name)
    changed = await conn.scalar(
        update(source_items)
        .where(source_items.c.id == iid, source_items.c.state == "active")
        .values(state="removed", updated_at=func.now())
        .returning(source_items.c.id)
    )
    if changed is None:
        return UploadResult(iid, name, "not_found")
    job = await enqueue(conn, "ingest_item", {"item_id": iid}, brain_id=brain_id, dedupe_key=iid)
    return UploadResult(iid, name, "queued" if job else "already_queued", job)
