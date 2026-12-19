from __future__ import annotations

from datetime import UTC, datetime

import pytest
from brain_parser_sdk import ParsedSection
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from company_brain.db.tables import brains, chunks, episodes, source_items, sources
from company_brain.errors import BrainError
from company_brain.ingest.episodes import (
    ActiveEpisode,
    EpisodePlan,
    ParserInfo,
    apply_episodes,
    content_hash,
    episode_id,
    plan_episodes,
)

MD = ParserInfo("markdown", "1.0.0", 1)
MD_PATCH = ParserInfo("markdown", "1.0.1", 1)
MD_MAJOR = ParserInfo("markdown", "2.0.0", 2)


def sec(
    key: str, text: str, *, heading: tuple[str, ...] = (), occurred_at: str | None = None
) -> ParsedSection:
    return ParsedSection(section_key=key, heading_path=list(heading), markdown=text, occurred_at=occurred_at)


def active(item: str, key: str, text: str, ordinal: int = 0, scheme: int = 1) -> ActiveEpisode:
    h = content_hash(text)
    return ActiveEpisode(episode_id(item, "markdown", scheme, key, h), key, h, scheme, ordinal, ())


# ------------------------------------------------------------------ pure plan


def test_hash_and_id_are_stable() -> None:
    assert content_hash("a  \r\nb\n\n") == content_hash("a\nb")
    assert content_hash("a") != content_hash("b")
    one = episode_id("it", "markdown", 1, "intro", "h")
    assert one == episode_id("it", "markdown", 1, "intro", "h")
    assert one.startswith("ep_") and len(one) == 35
    assert one != episode_id("it", "markdown", 2, "intro", "h")


def test_first_ingestion_creates_everything() -> None:
    plan = plan_episodes("it", [sec("a", "A"), sec("b", "B")], MD, [])
    assert [e.section_key for e in plan.create] == ["a", "b"]
    assert [e.ordinal for e in plan.create] == [0, 1]
    assert plan.summary() == {
        "created": 2, "duplicates": 0, "kept": 0, "superseded": 0, "removed": 0, "promoted": 0,
    }  # fmt: skip


def test_keep_supersede_remove_move() -> None:
    old = [active("it", "a", "A", 0), active("it", "b", "B", 1), active("it", "c", "C", 2)]
    plan = plan_episodes("it", [sec("new", "N"), sec("a", "A"), sec("b", "B2")], MD_PATCH, old)
    assert plan.keep == (old[0].id,)
    assert plan.move == ((old[0].id, 1, ()),)
    assert plan.supersede == (old[1].id,)
    assert plan.remove == (old[2].id,)
    created = {e.section_key: e for e in plan.create}
    assert set(created) == {"new", "b"}
    assert created["b"].replaces == old[1].id
    assert plan.changed


def test_identical_output_changes_nothing() -> None:
    old = [active("it", "a", "A", 0)]
    plan = plan_episodes("it", [sec("a", "A")], MD_PATCH, old)
    assert plan.keep == (old[0].id,) and not plan.changed


def test_a_new_section_scheme_replaces_everything() -> None:
    old = [active("it", "a", "A")]
    plan = plan_episodes("it", [sec("a", "A")], MD_MAJOR, old)
    assert plan.remove == (old[0].id,)
    assert plan.create[0].id != old[0].id


def test_duplicates_and_dates() -> None:
    plan = plan_episodes(
        "it",
        [sec("a", "A", occurred_at="2026-03-01"), sec("b", "B", occurred_at="2026-03-02T10:00:00+01:00"),
         sec("c", "C", occurred_at="not a date")],
        MD,
        [],
        document_date=datetime(2026, 1, 1, tzinfo=UTC),
        elsewhere={content_hash("B"): "ep_other"},
    )  # fmt: skip
    a, b, c = plan.create
    assert a.occurred_at == datetime(2026, 3, 1, tzinfo=UTC)
    assert b.occurred_at is not None and b.occurred_at.utcoffset() is not None
    assert c.occurred_at == datetime(2026, 1, 1, tzinfo=UTC)
    assert (a.duplicate_of, b.duplicate_of) == (None, "ep_other")
    assert plan.summary()["duplicates"] == 1


def test_repeated_section_keys_are_a_parser_bug() -> None:
    with pytest.raises(BrainError, match="repeated section keys"):
        plan_episodes("it", [sec("a", "A"), sec("a", "B")], MD, [])


# ------------------------------------------------------------------ database


async def _setup(conn: AsyncConnection, *items: str) -> None:
    await conn.execute(insert(brains).values(id="br_1", name="B", pack_ref="core@1.1.0"))
    await conn.execute(insert(sources).values(id="src_1", brain_id="br_1", name="S", type="upload"))
    for item in items:
        await conn.execute(
            insert(source_items).values(
                id=item,
                source_id="src_1",
                brain_id="br_1",
                origin_id=item,
                name=item,
                mime_type="text/markdown",
            )
        )


async def _ingest(
    db: AsyncEngine, item: str, sections: list[ParsedSection], parser: ParserInfo = MD
) -> EpisodePlan:
    async with db.begin() as conn:
        return await apply_episodes(conn, brain_id="br_1", item_id=item, sections=sections, parser=parser)


async def test_ingesting_twice_writes_once(db: AsyncEngine) -> None:
    async with db.begin() as conn:
        await _setup(conn, "it_1")
    first = await _ingest(db, "it_1", [sec("a", "A"), sec("b", "B")])
    second = await _ingest(db, "it_1", [sec("a", "A"), sec("b", "B")], MD_PATCH)
    assert first.summary()["created"] == 2
    assert second.summary()["kept"] == 2 and not second.changed
    async with db.connect() as conn:
        assert await conn.scalar(select(source_items.c.parser_version)) == "1.0.1"
        assert len((await conn.execute(select(episodes))).all()) == 2


async def test_edit_then_undo_reuses_the_old_episode(db: AsyncEngine) -> None:
    async with db.begin() as conn:
        await _setup(conn, "it_1")
    original = await _ingest(db, "it_1", [sec("a", "A")])
    async with db.begin() as conn:
        await conn.execute(
            insert(chunks).values(
                id="c1", episode_id=original.create[0].id, brain_id="br_1", ordinal=0, text="A",
                ts_config="simple", tsv="'a':1",
            )
        )  # fmt: skip
    edited = await _ingest(db, "it_1", [sec("a", "A edited")])
    assert edited.supersede == (original.create[0].id,)
    async with db.connect() as conn:
        assert (await conn.execute(select(chunks))).first() is None, "retired episodes lose their chunks"

    undone = await _ingest(db, "it_1", [sec("a", "A")])
    assert undone.create[0].id == original.create[0].id
    async with db.connect() as conn:
        rows = {r.id: r for r in await conn.execute(select(episodes))}
    assert rows[original.create[0].id].state == "active"
    assert rows[original.create[0].id].chunks_status == "pending"
    assert rows[edited.create[0].id].state == "superseded"


async def test_duplicates_are_skipped_and_promoted(db: AsyncEngine) -> None:
    async with db.begin() as conn:
        await _setup(conn, "it_1", "it_2", "it_3")
    first = await _ingest(db, "it_1", [sec("a", "Shared text")])
    copy = await _ingest(db, "it_2", [sec("x", "Shared text")])
    third = await _ingest(db, "it_3", [sec("y", "Shared text")])
    original = first.create[0].id
    assert copy.create[0].duplicate_of == original
    assert third.create[0].duplicate_of == original

    gone = await _ingest(db, "it_1", [])
    assert gone.remove == (original,)
    assert gone.promoted == (copy.create[0].id,)
    async with db.connect() as conn:
        rows = {r.id: r for r in await conn.execute(select(episodes))}
    heir, other = rows[copy.create[0].id], rows[third.create[0].id]
    assert (heir.duplicate_of, heir.chunks_status, heir.graph_status) == (None, "pending", "pending")
    assert other.duplicate_of == heir.id and other.chunks_status == "skipped"


async def test_new_scheme_and_unknown_item(db: AsyncEngine) -> None:
    async with db.begin() as conn:
        await _setup(conn, "it_1")
    await _ingest(db, "it_1", [sec("a", "A")])
    upgraded = await _ingest(db, "it_1", [sec("a", "A")], MD_MAJOR)
    assert len(upgraded.remove) == 1 and len(upgraded.create) == 1
    async with db.connect() as conn:
        schemes = {(r.section_scheme, r.state) for r in await conn.execute(select(episodes))}
    assert schemes == {(1, "removed"), (2, "active")}
    with pytest.raises(BrainError, match="does not exist"):
        await _ingest(db, "it_missing", [sec("a", "A")])
