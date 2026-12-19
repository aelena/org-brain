from __future__ import annotations

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import insert, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from company_brain.cli import main
from company_brain.db import database_url
from company_brain.db.tables import brains, chunks, episodes, jobs, metadata, source_items, sources
from company_brain.errors import ConfigError


async def test_migrations_match_the_tables(db: AsyncEngine) -> None:
    """Fails when tables.py changes without a migration (or the other way round)."""
    async with db.connect() as conn:
        diff = await conn.run_sync(
            lambda sync: compare_metadata(
                MigrationContext.configure(sync, opts={"compare_type": True}), metadata
            )
        )
    assert diff == []


async def _brain_with_item(conn: AsyncConnection) -> None:
    await conn.execute(insert(brains).values(id="br_1", name="Ventas", pack_ref="sales@0.3.0"))
    await conn.execute(insert(sources).values(id="src_1", brain_id="br_1", name="Subidas", type="upload"))
    await conn.execute(
        insert(source_items).values(
            id="it_1",
            source_id="src_1",
            brain_id="br_1",
            origin_id="a.md",
            name="a.md",
            mime_type="text/markdown",
        )
    )


async def test_constraints_and_full_text(db: AsyncEngine) -> None:
    async with db.begin() as conn:
        await _brain_with_item(conn)
        values = dict(
            brain_id="br_1",
            item_id="it_1",
            section_key="intro",
            ordinal=0,
            markdown="# Intro\n",
            content_hash="h",
            parser_name="markdown",
            parser_version="1.0.0",
            section_scheme=1,
        )
        await conn.execute(insert(episodes).values(id="ep_1", **values))
        await conn.execute(
            insert(chunks).values(
                id="ep_1:0",
                episode_id="ep_1",
                brain_id="br_1",
                ordinal=0,
                text="Oportunidades en negociación",
                ts_config="spanish",
                tsv=text("to_tsvector('spanish', 'Oportunidades en negociación')"),
            )
        )
        hit = await conn.scalar(
            select(chunks.c.id).where(
                chunks.c.tsv.op("@@")(text("plainto_tsquery('spanish', 'oportunidad')"))
            )
        )
        assert hit == "ep_1:0"
    with pytest.raises(IntegrityError):
        async with db.begin() as conn:
            await conn.execute(insert(brains).values(id="br_2", name="x", pack_ref="core@1", state="deleted"))


async def test_one_open_job_per_dedupe_key(db: AsyncEngine) -> None:
    async with db.begin() as conn:
        await conn.execute(insert(jobs).values(kind="ingest_item", dedupe_key="it_1"))
        await conn.execute(insert(jobs).values(kind="ingest_item", dedupe_key="it_1", status="done"))
    with pytest.raises(IntegrityError):
        async with db.begin() as conn:
            await conn.execute(insert(jobs).values(kind="ingest_item", dedupe_key="it_1"))


def test_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BRAIN_DATABASE_URL", raising=False)
    with pytest.raises(ConfigError, match="BRAIN_DATABASE_URL"):
        database_url()
    assert database_url("postgresql://u:p@h:1/d") == "postgresql+psycopg://u:p@h:1/d"
    with pytest.raises(ConfigError, match="PostgreSQL"):
        database_url("sqlite:///x.db")


def test_cli_db_commands(database_url_for_cli: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["db", "upgrade"]) == 0
    assert main(["db", "current"]) == 0
    assert "current 0001, latest 0001" in capsys.readouterr().out


def test_cli_db_without_url(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv("BRAIN_DATABASE_URL", raising=False)
    assert main(["db", "upgrade"]) == 1
    assert main(["db", "current"]) == 1
    assert "BRAIN_DATABASE_URL" in capsys.readouterr().err


@pytest.fixture
def database_url_for_cli(database_url: str, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv("BRAIN_DATABASE_URL", database_url)
    return database_url
