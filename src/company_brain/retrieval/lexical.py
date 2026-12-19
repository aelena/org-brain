"""Lexical search: chunks that share any word with the query, ranked by ``ts_rank``.

The query is normalised with the brain's text search configuration (the one
its chunks were indexed with) and its lexemes are joined with OR: a question
in natural language rarely has every word in one chunk, so AND finds nothing.
Headings weigh more than body text (weights A and B, see ``ingest.chunks``).
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncConnection

from company_brain.db.tables import brains
from company_brain.errors import ConfigError

_SEARCH = text(
    """
    WITH q AS (
        SELECT to_tsquery('simple', string_agg(quote_literal(lexeme), ' | ')) AS query
        FROM unnest(tsvector_to_array(to_tsvector(CAST(:config AS regconfig), :query))) AS lexeme
        WHERE strpos(lexeme, chr(92)) = 0
    )
    SELECT c.id, e.item_id, si.name, e.heading_path, c.text, ts_rank(c.tsv, q.query) AS rank
    FROM q, chunks c
    JOIN episodes e ON e.id = c.episode_id
    JOIN source_items si ON si.id = e.item_id
    WHERE q.query IS NOT NULL
      AND c.brain_id = :brain_id
      AND c.tsv @@ q.query
      AND e.state = 'active'
      AND si.state = 'active'
    ORDER BY rank DESC, c.id
    LIMIT :limit
    """
)


@dataclass(frozen=True)
class ChunkHit:
    chunk_id: str
    item_id: str
    item_name: str
    heading_path: tuple[str, ...]
    text: str
    rank: float


async def lexical_search(
    conn: AsyncConnection, *, brain_id: str, query: str, limit: int = 20
) -> list[ChunkHit]:
    """The best ``limit`` chunks of a brain for ``query``; empty when no word of it is indexed."""
    config = await conn.scalar(select(brains.c.language).where(brains.c.id == brain_id))
    if config is None:
        raise ConfigError(f"unknown brain {brain_id}")
    rows = await conn.execute(
        _SEARCH, {"config": config, "query": query, "brain_id": brain_id, "limit": limit}
    )
    return [
        ChunkHit(row.id, row.item_id, row.name, tuple(row.heading_path), row.text, float(row.rank))
        for row in rows
    ]


def rank_documents(hits: list[ChunkHit]) -> list[str]:
    """Document names in the order of their best chunk."""
    seen: dict[str, None] = {}
    for hit in hits:
        seen.setdefault(hit.item_name, None)
    return list(seen)
