"""Episodes: the sections of a document, the unit everything else derives from.

``plan_episodes`` compares what a parser produced with the item's active
episodes and decides, without touching the database, what happens to each
section. ``apply_episodes`` writes that plan in the caller's transaction.

- Same ``section_key`` and same text: **keep** (its position is refreshed if it
  moved).
- Same key, different text: a new episode is **created** and the old one is
  **superseded**: a text that no longer exists keeps no facts.
- A key that is gone, a renamed heading included: **removed**.
- A different ``section_scheme``: keys cannot be compared, so every old
  episode is removed and every new one created (docs/architecture.md, D-08).
- The same text already active in another document of the brain: created as a
  **duplicate** of it, with its indexes skipped, so it is not paid for twice.
  When the original is retired, a duplicate takes its place.

Retiring never deletes an episode row; its chunks, which are derived, go.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

from brain_parser_sdk import ParsedSection
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from company_brain.db.tables import chunks, episodes, source_items
from company_brain.errors import BrainError

__all__ = [
    "ActiveEpisode",
    "EpisodePlan",
    "NewEpisode",
    "ParserInfo",
    "apply_episodes",
    "content_hash",
    "episode_id",
    "plan_episodes",
    "retire_item",
]

_TRAILING_SPACE = re.compile(r"[ \t]+$", re.M)


def content_hash(markdown: str) -> str:
    """sha256 of the text with line endings and trailing spaces normalised."""
    normal = _TRAILING_SPACE.sub("", markdown.replace("\r\n", "\n")).strip()
    return hashlib.sha256(normal.encode("utf-8")).hexdigest()


def episode_id(item_id: str, parser_name: str, section_scheme: int, section_key: str, hash_: str) -> str:
    """Deterministic: ingesting the same text with the same parser gives the same id.

    The parser version is left out on purpose: a patch with identical output
    must not reprocess anything.
    """
    raw = "\x1f".join((item_id, parser_name, str(section_scheme), section_key, hash_))
    return "ep_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


@dataclass(frozen=True)
class ParserInfo:
    name: str
    version: str
    section_scheme: int


@dataclass(frozen=True)
class ActiveEpisode:
    id: str
    section_key: str
    content_hash: str
    section_scheme: int
    ordinal: int
    heading_path: tuple[str, ...]


@dataclass(frozen=True)
class NewEpisode:
    id: str
    section_key: str
    heading_path: tuple[str, ...]
    ordinal: int
    markdown: str
    content_hash: str
    occurred_at: datetime | None
    time_source: str
    duplicate_of: str | None = None
    replaces: str | None = None


@dataclass(frozen=True)
class EpisodePlan:
    create: tuple[NewEpisode, ...] = ()
    keep: tuple[str, ...] = ()
    move: tuple[tuple[str, int, tuple[str, ...]], ...] = ()
    """Kept episodes whose position or heading path changed: (id, ordinal, heading_path)."""
    supersede: tuple[str, ...] = ()
    remove: tuple[str, ...] = ()
    promoted: tuple[str, ...] = field(default=())
    """Filled by ``apply_episodes``: duplicates that took the place of a retired original."""

    @property
    def retired(self) -> tuple[str, ...]:
        return (*self.supersede, *self.remove)

    @property
    def changed(self) -> bool:
        return bool(self.create or self.move or self.retired)

    def summary(self) -> dict[str, int]:
        return {
            "created": len(self.create),
            "duplicates": sum(e.duplicate_of is not None for e in self.create),
            "kept": len(self.keep),
            "superseded": len(self.supersede),
            "removed": len(self.remove),
            "promoted": len(self.promoted),
        }


def _occurred_at(value: str | None, default: datetime | None) -> datetime | None:
    if not value:
        return default
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        try:
            parsed = datetime.combine(date.fromisoformat(value), datetime.min.time())
        except ValueError:
            return default
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def plan_episodes(
    item_id: str,
    sections: Sequence[ParsedSection],
    parser: ParserInfo,
    active: Iterable[ActiveEpisode],
    *,
    document_date: datetime | None = None,
    elsewhere: dict[str, str] | None = None,
) -> EpisodePlan:
    """What to do with each section. Pure: the caller reads ``active`` and ``elsewhere``.

    ``elsewhere`` maps a content hash to an active, non-duplicate episode of
    another document of the same brain.
    """
    keys = [s.section_key for s in sections]
    repeated = sorted({k for k in keys if keys.count(k) > 1})
    if repeated:
        raise BrainError(f"parser {parser.name} produced repeated section keys {repeated} for {item_id}")
    elsewhere = elsewhere or {}
    current = {e.section_key: e for e in active if e.section_scheme == parser.section_scheme}
    incomparable = [e.id for e in active if e.section_scheme != parser.section_scheme]

    create: list[NewEpisode] = []
    keep: list[str] = []
    move: list[tuple[str, int, tuple[str, ...]]] = []
    supersede: list[str] = []
    for ordinal, section in enumerate(sections):
        hash_ = content_hash(section.markdown)
        heading = tuple(section.heading_path)
        old = current.pop(section.section_key, None)
        if old is not None and old.content_hash == hash_:
            keep.append(old.id)
            if (old.ordinal, old.heading_path) != (ordinal, heading):
                move.append((old.id, ordinal, heading))
            continue
        if old is not None:
            supersede.append(old.id)
        create.append(
            NewEpisode(
                id=episode_id(item_id, parser.name, parser.section_scheme, section.section_key, hash_),
                section_key=section.section_key,
                heading_path=heading,
                ordinal=ordinal,
                markdown=section.markdown,
                content_hash=hash_,
                occurred_at=_occurred_at(section.occurred_at, document_date),
                time_source=section.time_source,
                duplicate_of=elsewhere.get(hash_),
                replaces=old.id if old else None,
            )
        )
    remove = [e.id for e in current.values()] + incomparable
    return EpisodePlan(tuple(create), tuple(keep), tuple(move), tuple(supersede), tuple(sorted(remove)))


async def _active(conn: AsyncConnection, item_id: str) -> list[ActiveEpisode]:
    rows = await conn.execute(
        select(
            episodes.c.id,
            episodes.c.section_key,
            episodes.c.content_hash,
            episodes.c.section_scheme,
            episodes.c.ordinal,
            episodes.c.heading_path,
        ).where(episodes.c.item_id == item_id, episodes.c.state == "active")
    )
    return [
        ActiveEpisode(r.id, r.section_key, r.content_hash, r.section_scheme, r.ordinal, tuple(r.heading_path))
        for r in rows
    ]


async def _elsewhere(conn: AsyncConnection, brain_id: str, item_id: str, hashes: set[str]) -> dict[str, str]:
    if not hashes:
        return {}
    rows = await conn.execute(
        select(episodes.c.content_hash, func.min(episodes.c.id))
        .where(
            episodes.c.brain_id == brain_id,
            episodes.c.item_id != item_id,
            episodes.c.state == "active",
            episodes.c.duplicate_of.is_(None),
            episodes.c.content_hash.in_(hashes),
        )
        .group_by(episodes.c.content_hash)
    )
    return {h: i for h, i in rows.tuples()}


async def _promote_duplicates(conn: AsyncConnection, retired: Sequence[str]) -> list[str]:
    """The oldest active duplicate of each retired original becomes the original."""
    promoted: list[str] = []
    for original in retired:
        heir = await conn.scalar(
            select(episodes.c.id)
            .where(episodes.c.duplicate_of == original, episodes.c.state == "active")
            .order_by(episodes.c.created_at, episodes.c.id)
            .limit(1)
        )
        if heir is None:
            continue
        await conn.execute(
            update(episodes)
            .where(episodes.c.id == heir)
            .values(duplicate_of=None, chunks_status="pending", graph_status="pending", updated_at=func.now())
        )
        await conn.execute(
            update(episodes)
            .where(episodes.c.duplicate_of == original, episodes.c.id != heir)
            .values(duplicate_of=heir, updated_at=func.now())
        )
        promoted.append(heir)
    return promoted


async def _retire(conn: AsyncConnection, supersede: Sequence[str], remove: Sequence[str]) -> list[str]:
    """Mark episodes retired, drop their chunks, promote their duplicates. Returns the promoted."""
    for state, ids in (("superseded", supersede), ("removed", remove)):
        if ids:
            await conn.execute(
                update(episodes)
                .where(episodes.c.id.in_(ids))
                .values(state=state, state_changed_at=func.now(), updated_at=func.now())
            )
    retired = [*supersede, *remove]
    if retired:
        await conn.execute(delete(chunks).where(chunks.c.episode_id.in_(retired)))
    return await _promote_duplicates(conn, retired)


async def _lock_item(conn: AsyncConnection, item_id: str) -> None:
    locked = await conn.scalar(
        select(source_items.c.id).where(source_items.c.id == item_id).with_for_update()
    )
    if locked is None:
        raise BrainError(f"source item {item_id} does not exist")


async def retire_item(conn: AsyncConnection, item_id: str) -> EpisodePlan:
    """The document is gone: remove all its active episodes, in the caller's transaction."""
    await _lock_item(conn, item_id)
    ids = tuple(sorted(e.id for e in await _active(conn, item_id)))
    promoted = await _retire(conn, (), ids)
    return EpisodePlan(remove=ids, promoted=tuple(promoted))


async def apply_episodes(
    conn: AsyncConnection,
    *,
    brain_id: str,
    item_id: str,
    sections: Sequence[ParsedSection],
    parser: ParserInfo,
    document_date: datetime | None = None,
    fallback_reason: str | None = None,
) -> EpisodePlan:
    """Plan and write in the caller's transaction. The item row is locked meanwhile."""
    await _lock_item(conn, item_id)
    active = await _active(conn, item_id)
    hashes = {content_hash(s.markdown) for s in sections}
    plan = plan_episodes(
        item_id,
        sections,
        parser,
        active,
        document_date=document_date,
        elsewhere=await _elsewhere(conn, brain_id, item_id, hashes),
    )

    promoted = await _retire(conn, plan.supersede, plan.remove)
    for new in plan.create:
        skipped = "skipped" if new.duplicate_of else "pending"
        values: dict[str, Any] = {
            "brain_id": brain_id,
            "item_id": item_id,
            "section_key": new.section_key,
            "heading_path": list(new.heading_path),
            "ordinal": new.ordinal,
            "markdown": new.markdown,
            "content_hash": new.content_hash,
            "occurred_at": new.occurred_at,
            "time_source": new.time_source,
            "parser_name": parser.name,
            "parser_version": parser.version,
            "section_scheme": parser.section_scheme,
            "state": "active",
            "duplicate_of": new.duplicate_of,
            "chunks_status": skipped,
            "graph_status": skipped,
        }
        # The same text coming back after an edit was undone reuses its old episode.
        stmt = pg_insert(episodes).values(id=new.id, **values)
        await conn.execute(
            stmt.on_conflict_do_update(
                index_elements=[episodes.c.id],
                set_={**values, "state_changed_at": func.now(), "updated_at": func.now()},
            )
        )
    for id_, ordinal, heading in plan.move:
        await conn.execute(
            update(episodes)
            .where(episodes.c.id == id_)
            .values(ordinal=ordinal, heading_path=list(heading), updated_at=func.now())
        )

    await conn.execute(
        update(source_items)
        .where(source_items.c.id == item_id)
        .values(
            parser_name=parser.name,
            parser_version=parser.version,
            section_scheme=parser.section_scheme,
            fallback_reason=fallback_reason,
            ingested_at=func.now(),
            updated_at=func.now(),
        )
    )
    return EpisodePlan(plan.create, plan.keep, plan.move, plan.supersede, plan.remove, tuple(promoted))
