"""Folder sources: every file under a directory, kept in step by ``brain sync``.

A neutral way in for documents: a local or mounted folder, a network share, a
folder that OneDrive or SharePoint keeps synchronised. The connector knows
nothing of where the files came from::

    sources:
      - id: src_sales_shared
        name: Shared drive
        type: folder
        target:
          path: ${SALES_SHARE}/proposals   # ~ and environment variables expand
          recursive: true                  # default
          exclude: ["archive/*", "*.tmp"]  # globs on the path inside the folder

A document's identity is its path inside the folder, with forward slashes, so
a file moved to another subfolder is a new document and the old one is
removed. A sync reads only files whose modification time or size changed, and
queues one ``ingest_item`` job per new or changed file, the same jobs uploads
queue. Files no longer there, or no longer accepted by the filters, are
removed from the brain, but only after a complete scan: a missing folder or a
directory that cannot be read removes nothing.

Hidden files and folders (``.name``) and Office lock files (``~$name``) are
skipped. Symbolic links to directories are not followed. The original bytes go
to the blob store, so a file that changes while it is being ingested does not
change what the worker parses.
"""

from __future__ import annotations

import fnmatch
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from company_brain.blobs import BlobStore
from company_brain.connectors.items import SourceRow, check_file, load_source, mark_removed, store_item
from company_brain.db.tables import brains, source_items, sources
from company_brain.errors import RejectedError

__all__ = ["FolderFile", "SyncReport", "folder_root", "folder_sources", "scan_folder", "sync_folder"]


@dataclass(frozen=True)
class FolderFile:
    origin_id: str
    """Path inside the folder, with forward slashes."""
    path: Path
    size: int
    etag: str
    """Modification time in nanoseconds and size: changes when the file does."""


@dataclass
class SyncReport:
    source_id: str
    queued: list[str] = field(default_factory=list)
    unchanged: int = 0
    removed: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    """Files the filters refuse, with the reason."""
    errors: list[tuple[str, str]] = field(default_factory=list)
    """Files or directories that could not be read."""
    removals_skipped: bool = False
    """True when the scan was incomplete, so nothing was removed."""


def folder_root(target: dict[str, Any]) -> Path:
    raw = target.get("path")
    if not isinstance(raw, str) or not raw.strip():
        raise RejectedError("folder_missing", "folder source has no target.path")
    return Path(os.path.expandvars(os.path.expanduser(raw.strip())))


def _hidden(name: str) -> bool:
    return name.startswith(".") or name.startswith("~$")


def scan_folder(
    root: Path, *, recursive: bool = True, exclude: tuple[str, ...] = ()
) -> tuple[list[FolderFile], list[tuple[str, str]]]:
    """Every file under ``root`` (sorted by path) and the errors met on the way."""
    if not root.is_dir():
        raise RejectedError("folder_missing", f"{root} is not a directory that can be read")
    found: list[FolderFile] = []
    errors: list[tuple[str, str]] = []

    def on_error(exc: OSError) -> None:
        errors.append((str(exc.filename or root), exc.strerror or str(exc)))

    for current, dirs, files in os.walk(root, onerror=on_error, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not _hidden(d)) if recursive else []
        for name in sorted(files):
            if _hidden(name):
                continue
            path = Path(current) / name
            rel = path.relative_to(root).as_posix()
            if any(fnmatch.fnmatchcase(rel, pattern) for pattern in exclude):
                continue
            try:
                stat = path.stat()
            except OSError as exc:
                errors.append((rel, exc.strerror or str(exc)))
                continue
            found.append(FolderFile(rel, path, stat.st_size, f"{stat.st_mtime_ns}-{stat.st_size}"))
    found.sort(key=lambda f: f.origin_id)
    return found, errors


async def folder_sources(
    conn: AsyncConnection, brain_id: str | None = None, source_id: str | None = None
) -> list[tuple[str, str]]:
    """(brain id, source id) of every enabled folder source of an active brain."""
    stmt = (
        select(sources.c.brain_id, sources.c.id)
        .join(brains, brains.c.id == sources.c.brain_id)
        .where(sources.c.type == "folder", sources.c.state == "enabled", brains.c.state == "active")
        .order_by(sources.c.brain_id, sources.c.id)
    )
    if brain_id is not None:
        stmt = stmt.where(sources.c.brain_id == brain_id)
    if source_id is not None:
        stmt = stmt.where(sources.c.id == source_id)
    return [(r[0], r[1]) for r in await conn.execute(stmt)]


async def sync_folder(engine: AsyncEngine, blobs: BlobStore, *, brain_id: str, source_id: str) -> SyncReport:
    """Bring one folder source in step with its folder. One transaction per file."""
    async with engine.connect() as conn:
        source: SourceRow = await load_source(conn, brain_id, source_id, "folder")
        known = {
            r.origin_id: (r.etag, r.name)
            for r in await conn.execute(
                select(source_items.c.origin_id, source_items.c.etag, source_items.c.name).where(
                    source_items.c.source_id == source_id, source_items.c.state == "active"
                )
            )
        }
    target = source.target
    files, errors = scan_folder(
        folder_root(target),
        recursive=bool(target.get("recursive", True)),
        exclude=tuple(target.get("exclude") or ()),
    )
    report = SyncReport(source_id, errors=errors)
    seen: set[str] = set()

    for f in files:
        try:
            check_file(f.path.name, f.size, source.filters)
        except RejectedError as exc:
            report.skipped.append((f.origin_id, str(exc)))
            continue
        seen.add(f.origin_id)
        if f.origin_id in known and known[f.origin_id][0] == f.etag:
            report.unchanged += 1
            continue
        try:
            content = f.path.read_bytes()
        except OSError as exc:
            report.errors.append((f.origin_id, exc.strerror or str(exc)))
            continue
        try:
            async with engine.begin() as conn:
                result = await store_item(
                    conn,
                    blobs,
                    source,
                    origin_id=f.origin_id,
                    name=f.path.name,
                    content=content,
                    etag=f.etag,
                    metadata={"path": f.origin_id},
                )
        except RejectedError as exc:  # the file changed between stat and read
            report.skipped.append((f.origin_id, str(exc)))
            seen.discard(f.origin_id)
            continue
        if result.status == "unchanged":
            report.unchanged += 1
        else:
            report.queued.append(f.origin_id)

    gone = sorted(set(known) - seen)
    if report.errors and gone:
        report.removals_skipped = True
        return report
    for origin_id in gone:
        async with engine.begin() as conn:
            await mark_removed(conn, source, origin_id=origin_id, name=known[origin_id][1])
        report.removed.append(origin_id)
    return report
