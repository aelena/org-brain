"""The job queue, in Postgres.

A worker takes the oldest due job with ``FOR UPDATE SKIP LOCKED``: two workers
never take the same job and neither waits for the other. At most one job per
``dedupe_key`` is queued; one may be running meanwhile, so a change that
arrives while a document is being processed is never lost. A failed job is
retried with exponential backoff until ``max_attempts``; a job whose worker
died is requeued once it has been running longer than the stale limit.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from company_brain.db.tables import jobs

__all__ = ["Job", "claim", "enqueue", "fail", "finish", "requeue_stale"]

MAX_BACKOFF = timedelta(minutes=10)


@dataclass(frozen=True)
class Job:
    id: int
    kind: str
    brain_id: str | None
    params: dict[str, Any]
    attempts: int
    max_attempts: int


async def enqueue(
    conn: AsyncConnection,
    kind: str,
    params: dict[str, Any],
    *,
    brain_id: str | None = None,
    dedupe_key: str | None = None,
    max_attempts: int = 5,
) -> int | None:
    """Queue a job. Returns its id, or None when one with the same key is already queued."""
    stmt = pg_insert(jobs).values(
        kind=kind, params=params, brain_id=brain_id, dedupe_key=dedupe_key, max_attempts=max_attempts
    )
    if dedupe_key is not None:
        stmt = stmt.on_conflict_do_nothing(
            index_elements=["dedupe_key"], index_where=text("status = 'queued'")
        )
    job_id: int | None = await conn.scalar(stmt.returning(jobs.c.id))
    return job_id


async def claim(conn: AsyncConnection, worker_id: str) -> Job | None:
    due = (
        select(jobs.c.id)
        .where(jobs.c.status == "queued", jobs.c.run_after <= func.now())
        .order_by(jobs.c.run_after, jobs.c.id)
        .limit(1)
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    row = (
        await conn.execute(
            update(jobs)
            .where(jobs.c.id == due)
            .values(
                status="running",
                locked_by=worker_id,
                locked_at=func.now(),
                attempts=jobs.c.attempts + 1,
                updated_at=func.now(),
            )
            .returning(
                jobs.c.id, jobs.c.kind, jobs.c.brain_id, jobs.c.params, jobs.c.attempts, jobs.c.max_attempts
            )
        )
    ).first()
    return None if row is None else Job(*row)


async def finish(conn: AsyncConnection, job: Job, result: dict[str, Any]) -> None:
    await conn.execute(
        update(jobs)
        .where(jobs.c.id == job.id)
        .values(status="done", result=result, error=None, finished_at=func.now(), updated_at=func.now())
    )


async def _queued_twin(conn: AsyncConnection, job_id: int) -> int | None:
    """Another job queued for the same key: the one that will do the work instead."""
    twin = jobs.alias("twin")
    me = select(jobs.c.dedupe_key).where(jobs.c.id == job_id).scalar_subquery()
    found: int | None = await conn.scalar(
        select(twin.c.id)
        .where(twin.c.status == "queued", twin.c.dedupe_key == me, twin.c.id != job_id)
        .limit(1)
    )
    return found


async def fail(conn: AsyncConnection, job: Job, error: str, *, retry: bool = True) -> bool:
    """Record a failure. Returns True when the job will be retried.

    A job is not retried when another one for the same key is already queued:
    that one reads the document's current state and does the work.
    """
    twin = await _queued_twin(conn, job.id) if retry else None
    again = retry and twin is None and job.attempts < job.max_attempts
    if twin is not None:
        error = f"{error} (not retried: job {twin} is queued for the same key)"
    delay = min(timedelta(seconds=10 * 2 ** (job.attempts - 1)), MAX_BACKOFF)
    values: dict[str, Any] = {"error": error[:4000], "updated_at": func.now(), "locked_by": None}
    if again:
        values |= {"status": "queued", "run_after": func.now() + delay}
    else:
        values |= {"status": "error", "finished_at": func.now()}
    await conn.execute(update(jobs).where(jobs.c.id == job.id).values(**values))
    return again


async def requeue_stale(conn: AsyncConnection, older_than: timedelta) -> int:
    """Jobs left ``running`` by a worker that died go back to the queue, or to ``error``.

    One at a time, so two stale jobs of the same key never end up queued together.
    """
    stale = (
        await conn.execute(
            select(jobs.c.id, jobs.c.attempts, jobs.c.max_attempts)
            .where(jobs.c.status == "running", jobs.c.locked_at < func.now() - older_than)
            .order_by(jobs.c.id)
            .with_for_update(skip_locked=True)
        )
    ).all()
    for job_id, attempts, max_attempts in stale:
        again = attempts < max_attempts and await _queued_twin(conn, job_id) is None
        values: dict[str, Any] = {
            "error": "worker stopped while running the job",
            "locked_by": None,
            "updated_at": func.now(),
        }
        values |= (
            {"status": "queued", "run_after": func.now()}
            if again
            else {"status": "error", "finished_at": func.now()}
        )
        await conn.execute(update(jobs).where(jobs.c.id == job_id).values(**values))
    return len(stale)
