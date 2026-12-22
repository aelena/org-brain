"""What a deployment holds and what it is doing: brains, items, episodes, chunks and jobs.

Read-only counts, one query per table, grouped by brain. ``brain status`` prints
them; ``--json`` gives the same numbers to scripts and dashboards.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncConnection

from company_brain.db.tables import (
    EPISODE_STATES,
    JOB_STATUSES,
    brains,
    chunks,
    episodes,
    jobs,
    source_items,
    sources,
)

__all__ = ["BrainStatus", "JobError", "Status", "collect_status"]

GLOBAL = ""
"""Key for jobs with no brain."""


@dataclass
class JobError:
    id: int
    kind: str
    brain_id: str | None
    attempts: int
    error: str
    finished_at: datetime | None


@dataclass
class BrainStatus:
    id: str
    name: str
    pack_ref: str
    state: str
    sources: int = 0
    items: dict[str, int] = field(default_factory=dict)
    """Items by state, plus ``pending``: active items not ingested since their last change."""
    episodes: dict[str, int] = field(default_factory=dict)
    chunks_pending: int = 0
    """Active episodes whose chunks are not written yet."""
    chunks: int = 0
    jobs: dict[str, int] = field(default_factory=dict)


@dataclass
class Status:
    brains: list[BrainStatus]
    jobs: dict[str, int]
    """Every job, by status, including those with no brain."""
    oldest_queued_at: datetime | None
    recent_errors: list[JobError]

    def to_json(self) -> dict[str, Any]:
        def encode(value: Any) -> Any:
            if isinstance(value, datetime):
                return value.isoformat()
            if isinstance(value, dict):
                return {k: encode(v) for k, v in value.items()}
            if isinstance(value, list):
                return [encode(v) for v in value]
            return value

        result: dict[str, Any] = encode(asdict(self))
        return result


def _zeros(keys: tuple[str, ...]) -> dict[str, int]:
    return dict.fromkeys(keys, 0)


async def collect_status(conn: AsyncConnection, brain_id: str | None = None, *, errors: int = 5) -> Status:
    """Counts for every brain, or one. ``errors`` caps the failed jobs listed."""

    def only(column: Any) -> Any:
        return column == brain_id if brain_id is not None else True

    rows = await conn.execute(
        select(brains.c.id, brains.c.name, brains.c.pack_ref, brains.c.state)
        .where(only(brains.c.id))
        .order_by(brains.c.id)
    )
    by_id = {
        r.id: BrainStatus(
            r.id,
            r.name,
            r.pack_ref,
            r.state,
            items={"active": 0, "removed": 0, "pending": 0},
            episodes=_zeros(EPISODE_STATES),
            jobs=_zeros(JOB_STATUSES),
        )
        for r in rows
    }

    for row in await conn.execute(
        select(sources.c.brain_id, func.count()).where(only(sources.c.brain_id)).group_by(sources.c.brain_id)
    ):
        src_brain, n_sources = row
        if src_brain in by_id:
            by_id[src_brain].sources = n_sources

    pending = (source_items.c.state == "active") & (
        source_items.c.ingested_at.is_(None) | (source_items.c.ingested_at < source_items.c.modified_at)
    )
    for item_row in await conn.execute(
        select(
            source_items.c.brain_id,
            source_items.c.state,
            func.count(),
            func.count().filter(pending),
        )
        .where(only(source_items.c.brain_id))
        .group_by(source_items.c.brain_id, source_items.c.state)
    ):
        item_brain, item_state, n_items, n_pending = item_row
        if item_brain in by_id:
            by_id[item_brain].items[item_state] = n_items
            by_id[item_brain].items["pending"] += n_pending

    for ep_row in await conn.execute(
        select(
            episodes.c.brain_id,
            episodes.c.state,
            func.count(),
            func.sum(case((episodes.c.chunks_status == "pending", 1), else_=0)),
        )
        .where(only(episodes.c.brain_id))
        .group_by(episodes.c.brain_id, episodes.c.state)
    ):
        ep_brain, ep_state, n_episodes, n_unchunked = ep_row
        if ep_brain in by_id:
            by_id[ep_brain].episodes[ep_state] = n_episodes
            if ep_state == "active":
                by_id[ep_brain].chunks_pending = int(n_unchunked or 0)

    for chunk_row in await conn.execute(
        select(chunks.c.brain_id, func.count()).where(only(chunks.c.brain_id)).group_by(chunks.c.brain_id)
    ):
        chunk_brain, n_chunks = chunk_row
        if chunk_brain in by_id:
            by_id[chunk_brain].chunks = n_chunks

    totals: dict[str, int] = _zeros(JOB_STATUSES)
    per_brain: dict[str, dict[str, int]] = defaultdict(lambda: _zeros(JOB_STATUSES))
    for job_row in await conn.execute(
        select(jobs.c.brain_id, jobs.c.status, func.count())
        .where(only(jobs.c.brain_id))
        .group_by(jobs.c.brain_id, jobs.c.status)
    ):
        job_brain, job_status, n_jobs = job_row
        totals[job_status] += n_jobs
        per_brain[job_brain or GLOBAL][job_status] += n_jobs
    for key, counts in per_brain.items():
        if key in by_id:
            by_id[key].jobs = counts

    oldest = await conn.scalar(
        select(func.min(jobs.c.created_at)).where(jobs.c.status == "queued", only(jobs.c.brain_id))
    )
    recent = [
        JobError(r.id, r.kind, r.brain_id, r.attempts, r.error or "", r.finished_at)
        for r in await conn.execute(
            select(jobs.c.id, jobs.c.kind, jobs.c.brain_id, jobs.c.attempts, jobs.c.error, jobs.c.finished_at)
            .where(jobs.c.status == "error", only(jobs.c.brain_id))
            .order_by(jobs.c.finished_at.desc().nulls_last(), jobs.c.id.desc())
            .limit(errors)
        )
    ]
    return Status(list(by_id.values()), totals, oldest, recent)
