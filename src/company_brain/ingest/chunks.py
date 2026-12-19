"""Chunks: the pieces of an episode that retrieval searches.

``split_chunks`` is pure: it splits an episode's Markdown into blocks
(paragraphs, lists, tables, fenced code, never cut in half unless a block alone
is too big) and packs them up to ``max_chars``. Characters stand in for tokens
until the embedding provider, and its tokenizer, is chosen (about 4 characters
per token for European languages).

``build_chunks`` writes the chunks of the episodes whose ``chunks_status`` is
``pending``, with a full-text vector in the brain's language: the heading path
weighs more (A) than the text (B). Rebuilding an episode replaces its chunks,
so running it twice writes the same thing. No context sentence and no vector
yet: they arrive with the model provider.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import Text, bindparam, cast, delete, func, insert, literal_column, select, update
from sqlalchemy.dialects.postgresql import REGCONFIG
from sqlalchemy.ext.asyncio import AsyncConnection

from company_brain.db.tables import brains, chunks, episodes

__all__ = ["ChunkSettings", "build_chunks", "split_chunks"]

_FENCE = re.compile(r"^(```|~~~)")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+(?=\S)")


@dataclass(frozen=True)
class ChunkSettings:
    max_chars: int = 1800
    """About 450 tokens."""
    min_chars: int = 200
    """A last chunk shorter than this joins the previous one, if they fit together."""

    def __post_init__(self) -> None:
        if not 0 < self.min_chars < self.max_chars:
            raise ValueError("chunk sizes need 0 < min_chars < max_chars")


def _blocks(markdown: str) -> list[str]:
    """Blank-line separated blocks; a fenced code block is one block, blank lines included."""
    blocks: list[str] = []
    current: list[str] = []
    fence: str | None = None
    for line in markdown.replace("\r\n", "\n").split("\n"):
        marker = _FENCE.match(line.strip())
        if fence:
            current.append(line)
            if marker and marker.group(1) == fence:
                fence = None
            continue
        if marker:
            fence = marker.group(1)
            current.append(line)
            continue
        if line.strip():
            current.append(line)
        elif current:
            blocks.append("\n".join(current).strip("\n"))
            current = []
    if current:
        blocks.append("\n".join(current).strip("\n"))
    return [b for b in blocks if b.strip()]


def _hard_split(text: str, limit: int) -> list[str]:
    """Sentences first; a sentence longer than the limit is cut at the last space before it."""
    pieces: list[str] = []
    for sentence in _SENTENCE_END.split(text):
        while len(sentence) > limit:
            cut = sentence.rfind(" ", 0, limit)
            cut = cut if cut > limit // 2 else limit
            pieces.append(sentence[:cut].rstrip())
            sentence = sentence[cut:].lstrip()
        if sentence:
            pieces.append(sentence)
    return pieces


def split_chunks(markdown: str, settings: ChunkSettings | None = None) -> list[str]:
    settings = settings or ChunkSettings()
    limit = settings.max_chars
    # Each unit carries the separator that goes before it: a blank line between
    # blocks, a space between the pieces of a block that had to be cut.
    units: list[tuple[str, str]] = []
    for block in _blocks(markdown):
        pieces = [block] if len(block) <= limit else _hard_split(block, limit)
        units.extend((piece, " " if n else "\n\n") for n, piece in enumerate(pieces))

    out: list[str] = []
    current = ""
    for unit, sep in units:
        candidate = f"{current}{sep}{unit}" if current else unit
        if len(candidate) <= limit:
            current = candidate
        else:
            out.append(current)
            current = unit
    if current:
        if out and len(current) < settings.min_chars and len(out[-1]) + 2 + len(current) <= limit:
            out[-1] = f"{out[-1]}\n\n{current}"
        else:
            out.append(current)
    return out


async def build_chunks(
    conn: AsyncConnection,
    *,
    episode_ids: Sequence[str] | None = None,
    limit: int = 200,
    settings: ChunkSettings | None = None,
) -> int:
    """Chunk pending episodes (those named, or any up to ``limit``). Returns how many episodes.

    Episodes are taken with ``FOR UPDATE SKIP LOCKED``: two workers never chunk
    the same one, and neither waits for the other.
    """
    query = (
        select(
            episodes.c.id,
            episodes.c.brain_id,
            episodes.c.markdown,
            episodes.c.heading_path,
            brains.c.language,
        )
        .join(brains, brains.c.id == episodes.c.brain_id)
        .where(
            episodes.c.chunks_status == "pending",
            episodes.c.state == "active",
            episodes.c.duplicate_of.is_(None),
        )
        .order_by(episodes.c.id)
        .limit(limit)
        .with_for_update(of=episodes, skip_locked=True)
    )
    if episode_ids is not None:
        query = query.where(episodes.c.id.in_(list(episode_ids)))
    rows = (await conn.execute(query)).all()
    if not rows:
        return 0

    ids = [r.id for r in rows]
    await conn.execute(delete(chunks).where(chunks.c.episode_id.in_(ids)))
    config = cast(bindparam("cfg"), REGCONFIG)
    tsv = func.setweight(func.to_tsvector(config, bindparam("headings")), literal_column("'A'")).op("||")(
        func.setweight(func.to_tsvector(config, bindparam("body")), literal_column("'B'"))
    )
    stmt = insert(chunks).values(
        id=bindparam("cid"),
        episode_id=bindparam("eid"),
        brain_id=bindparam("bid"),
        ordinal=bindparam("ord"),
        text=bindparam("body", type_=Text),
        ts_config=bindparam("cfg_name"),
        tsv=tsv,
    )
    params = [
        {
            "cid": f"{r.id}:{n}",
            "eid": r.id,
            "bid": r.brain_id,
            "ord": n,
            "body": piece,
            "headings": " ".join(r.heading_path),
            "cfg": r.language,
            "cfg_name": r.language,
        }
        for r in rows
        for n, piece in enumerate(split_chunks(r.markdown, settings))
    ]
    if params:
        await conn.execute(stmt, params)
    await conn.execute(
        update(episodes).where(episodes.c.id.in_(ids)).values(chunks_status="done", updated_at=func.now())
    )
    return len(ids)
