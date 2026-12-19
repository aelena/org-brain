"""The ingestion worker: takes jobs from the queue and runs them.

``ingest_item`` brings one document up to date with what its row says *when
the job runs*, not when it was queued: an active item is downloaded from the
blob store, parsed with its brain's pack, turned into episodes and chunked; a
removed item has its episodes retired. So a job queued for an upload that was
later removed does the right thing, and a queued job never needs updating.

Parsing runs outside any transaction (it can take minutes). Before writing,
the item row is locked and its content hash checked: if the document changed
meanwhile, this job writes nothing (``stale``) and the job queued by that
change does the work.
"""

from __future__ import annotations

import hashlib
import logging
import os
import socket
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from brain_parser_sdk import RawItem
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from company_brain.blobs import BlobStore
from company_brain.db.tables import brains, source_items, sources
from company_brain.errors import BrainError, ConfigError, NoParserError
from company_brain.ingest.chunks import build_chunks
from company_brain.ingest.episodes import ParserInfo, apply_episodes, retire_item
from company_brain.jobs import claim, fail, finish, requeue_stale
from company_brain.packs.cache import PackCache
from company_brain.packs.compile import parse_with_fallback

__all__ = ["JobOutcome", "Worker"]

logger = logging.getLogger(__name__)

STALE_AFTER = timedelta(minutes=30)
_PERMANENT = (NoParserError, ConfigError)
"""Failures a retry cannot fix: no parser for the file, a pack that does not compile."""


@dataclass(frozen=True)
class JobOutcome:
    job_id: int
    kind: str
    status: str
    """``done``, ``retry`` or ``error``."""
    result: dict[str, Any]


class Worker:
    def __init__(self, engine: AsyncEngine, blobs: BlobStore, packs: PackCache, worker_id: str | None = None):
        self.engine, self.blobs, self.packs = engine, blobs, packs
        self.worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}"

    async def run_once(self) -> JobOutcome | None:
        """Take one due job and run it. None when the queue has nothing due."""
        async with self.engine.begin() as conn:
            await requeue_stale(conn, STALE_AFTER)
            job = await claim(conn, self.worker_id)
        if job is None:
            return None
        try:
            if job.kind != "ingest_item":
                raise ConfigError(f"unknown job kind {job.kind!r}")
            result = await self._ingest_item(str(job.params["item_id"]))
        except Exception as exc:
            logger.exception("job %s (%s) failed", job.id, job.kind)
            async with self.engine.begin() as conn:
                again = await fail(
                    conn, job, f"{type(exc).__name__}: {exc}", retry=not isinstance(exc, _PERMANENT)
                )
            return JobOutcome(job.id, job.kind, "retry" if again else "error", {"error": str(exc)})
        async with self.engine.begin() as conn:
            await finish(conn, job, result)
        return JobOutcome(job.id, job.kind, "done", result)

    async def _ingest_item(self, item_id: str) -> dict[str, Any]:
        async with self.engine.connect() as conn:
            row = (
                await conn.execute(
                    select(
                        source_items,
                        sources.c.type.label("source_type"),
                        brains.c.pack_ref,
                        brains.c.state.label("brain_state"),
                    )
                    .join(sources, sources.c.id == source_items.c.source_id)
                    .join(brains, brains.c.id == source_items.c.brain_id)
                    .where(source_items.c.id == item_id)
                )
            ).first()
        if row is None:
            raise BrainError(f"source item {item_id} does not exist")

        if row.state == "removed":
            async with self.engine.begin() as conn:
                plan = await retire_item(conn, item_id)
                chunked = await build_chunks(conn, episode_ids=plan.promoted)
            return {"item_id": item_id, "action": "removed", **plan.summary(), "chunked": chunked}

        content = await self.blobs.get(row.blob_key)
        if hashlib.sha256(content).hexdigest() != row.content_hash:
            raise BrainError(f"blob {row.blob_key} does not match the content hash of {item_id}")
        compiled = await self.packs.get(row.pack_ref)
        raw = RawItem(
            source_type=row.source_type,
            mime_type=row.mime_type,
            name=row.name,
            content=content,
            metadata=dict(row.metadata),
        )
        outcome = await parse_with_fallback(compiled.parsers.select(raw), raw)
        parser = ParserInfo(outcome.parser.spec.name, outcome.parser.version, outcome.section_scheme)

        async with self.engine.begin() as conn:
            if not await self._still_current(conn, item_id, row.content_hash):
                return {"item_id": item_id, "action": "stale"}
            plan = await apply_episodes(
                conn,
                brain_id=row.brain_id,
                item_id=item_id,
                sections=outcome.document.sections,
                parser=parser,
                document_date=row.modified_at,
                fallback_reason=outcome.fallback_reason,
            )
            chunked = await build_chunks(conn, episode_ids=[*(e.id for e in plan.create), *plan.promoted])
        return {
            "item_id": item_id,
            "action": "ingested",
            "parser": f"{parser.name} {parser.version}",
            "fallback_reason": outcome.fallback_reason,
            **plan.summary(),
            "chunked": chunked,
        }

    @staticmethod
    async def _still_current(conn: AsyncConnection, item_id: str, content_hash: str | None) -> bool:
        now = (
            await conn.execute(
                select(source_items.c.content_hash, source_items.c.state)
                .where(source_items.c.id == item_id)
                .with_for_update()
            )
        ).first()
        return now is not None and now.state == "active" and now.content_hash == content_hash
