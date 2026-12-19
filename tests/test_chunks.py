from __future__ import annotations

import pytest
from brain_parser_sdk import ParsedSection
from sqlalchemy import insert, select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from company_brain.db.tables import brains, chunks, episodes, source_items, sources
from company_brain.ingest.chunks import ChunkSettings, build_chunks, split_chunks
from company_brain.ingest.episodes import ParserInfo, apply_episodes

SMALL = ChunkSettings(max_chars=120, min_chars=30)


# ------------------------------------------------------------------ pure split


def test_short_text_is_one_chunk() -> None:
    assert split_chunks("# Title\n\nOne paragraph.\n\nAnother.") == ["# Title\n\nOne paragraph.\n\nAnother."]
    assert split_chunks("") == []


def test_blocks_are_packed_and_never_cut() -> None:
    paras = [f"Paragraph {i} " + "word " * 15 for i in range(6)]
    out = split_chunks("\n\n".join(paras), SMALL)
    assert all(len(c) <= 120 for c in out)
    assert "\n\n".join(out).replace("\n\n", " ").split() == " ".join(paras).split()
    for p in paras:
        assert any(p.strip() in c for c in out), "a paragraph that fits is never cut"


def test_a_code_fence_stays_whole_with_its_blank_lines() -> None:
    code = "```python\ndef f():\n\n    return 1\n```"
    out = split_chunks(f"Before.\n\n{code}\n\nAfter.", SMALL)
    assert any(code in c for c in out)


def test_long_paragraph_splits_by_sentence_then_by_space() -> None:
    sentences = " ".join(f"Sentence number {i} has some words in it." for i in range(10))
    out = split_chunks(sentences, SMALL)
    assert len(out) > 1 and all(len(c) <= 120 for c in out)
    assert " ".join(out).split() == sentences.split()
    word_soup = "palabra " * 60
    out = split_chunks(word_soup, SMALL)
    assert all(len(c) <= 120 for c in out)
    assert " ".join(out).split() == word_soup.split()
    no_spaces = "x" * 300
    assert "".join(split_chunks(no_spaces, SMALL)) == no_spaces


def test_a_small_tail_joins_the_previous_chunk() -> None:
    out = split_chunks("A" * 80 + "\n\n" + "B" * 10, SMALL)
    assert out == ["A" * 80 + "\n\n" + "B" * 10]


def test_settings_are_checked() -> None:
    with pytest.raises(ValueError, match="min_chars < max_chars"):
        ChunkSettings(max_chars=100, min_chars=100)


# ------------------------------------------------------------------ database


async def _brain_with_episodes(
    db: AsyncEngine, sections: list[ParsedSection], *, item: str = "it_1"
) -> list[str]:
    async with db.begin() as conn:
        if await conn.scalar(select(brains.c.id)) is None:
            await conn.execute(
                insert(brains).values(id="br_1", name="B", pack_ref="core@1.1.0", language="spanish")
            )
            await conn.execute(insert(sources).values(id="src_1", brain_id="br_1", name="S", type="upload"))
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
        plan = await apply_episodes(
            conn, brain_id="br_1", item_id=item, sections=sections, parser=ParserInfo("markdown", "1.0.0", 1)
        )
    return [e.id for e in plan.create]


async def test_build_chunks_indexes_pending_episodes(db: AsyncEngine) -> None:
    [ep] = await _brain_with_episodes(
        db,
        [ParsedSection(section_key="precios", heading_path=["Propuesta", "Precios"],
                       markdown="Las oportunidades de renovación tienen descuento.")],
    )  # fmt: skip
    async with db.begin() as conn:
        assert await build_chunks(conn) == 1
    async with db.begin() as conn:
        assert await build_chunks(conn) == 0, "nothing pending any more"
        status = await conn.scalar(select(episodes.c.chunks_status).where(episodes.c.id == ep))
        row = (await conn.execute(select(chunks))).one()
        assert status == "done"
        assert (row.id, row.ts_config, row.ordinal) == (f"{ep}:0", "spanish", 0)
        stemmed = await conn.scalar(
            select(chunks.c.id).where(
                chunks.c.tsv.op("@@")(text("plainto_tsquery('spanish', 'oportunidad renovar')"))
            )
        )
        assert stemmed == row.id, "Spanish stemming: oportunidad matches oportunidades"
        weight = await conn.scalar(
            text("SELECT ts_rank(tsv, plainto_tsquery('spanish', 'precios')) FROM chunks")
        )
        body = await conn.scalar(
            text("SELECT ts_rank(tsv, plainto_tsquery('spanish', 'descuento')) FROM chunks")
        )
        assert weight > body, "a word in the heading path ranks higher"


async def test_rebuilding_replaces_and_duplicates_are_skipped(db: AsyncEngine) -> None:
    long = "\n\n".join(f"Párrafo {i}. " + "texto " * 60 for i in range(5))
    [ep] = await _brain_with_episodes(db, [ParsedSection(section_key="a", markdown=long)])
    [dup] = await _brain_with_episodes(db, [ParsedSection(section_key="b", markdown=long)], item="it_2")
    async with db.begin() as conn:
        assert await build_chunks(conn, episode_ids=[ep, dup]) == 1
        first = (await conn.execute(select(chunks.c.id).order_by(chunks.c.ordinal))).scalars().all()
        assert len(first) > 1 and all(c.startswith(ep) for c in first)
        await conn.execute(episodes.update().where(episodes.c.id == ep).values(chunks_status="pending"))
        assert await build_chunks(conn, episode_ids=[ep]) == 1
        again = (await conn.execute(select(chunks.c.id).order_by(chunks.c.ordinal))).scalars().all()
        assert again == first
