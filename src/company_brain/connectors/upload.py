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

from pathlib import PurePath

from sqlalchemy.ext.asyncio import AsyncConnection

from company_brain.blobs import BlobStore
from company_brain.connectors.items import MIME_TYPES, item_id, load_source, mark_removed, store_item
from company_brain.connectors.items import ItemResult as UploadResult
from company_brain.errors import RejectedError

__all__ = ["MIME_TYPES", "UploadResult", "item_id", "remove_upload", "upload"]


def _clean_name(filename: str) -> str:
    name = PurePath(filename.replace("\\", "/")).name.strip()
    if not name or name in {".", ".."}:
        raise RejectedError("invalid_name", f"not a file name: {filename!r}")
    return name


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
    source = await load_source(conn, brain_id, source_id, "upload")
    return await store_item(conn, blobs, source, origin_id=name, name=name, content=content)


async def remove_upload(
    conn: AsyncConnection, *, brain_id: str, source_id: str, filename: str
) -> UploadResult:
    """Take a document out of the brain. Its row stays, marked removed; the worker retires its episodes."""
    name = _clean_name(filename)
    source = await load_source(conn, brain_id, source_id, "upload")
    return await mark_removed(conn, source, origin_id=name, name=name)
