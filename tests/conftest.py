from __future__ import annotations

import asyncio
import os
import secrets
import shutil
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import psycopg
import pytest
import yaml
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncEngine

from company_brain.db import create_engine, upgrade
from company_brain.db.tables import metadata
from company_brain.packs.loader import PackRepository

ROOT = Path(__file__).resolve().parent.parent
PACKS = ROOT / "domain-packs"


@pytest.fixture(scope="session")
def repo() -> PackRepository:
    return PackRepository(PACKS)


@pytest.fixture
def packs_copy(tmp_path: Path) -> Path:
    """A writable copy of the example packs, for tests that break them."""
    target = tmp_path / "domain-packs"
    shutil.copytree(PACKS, target, ignore=shutil.ignore_patterns("generated"))
    return target


@pytest.fixture
def packs_root(tmp_path: Path) -> Path:
    """A pack with no imports that compiles with the markdown parser alone."""
    pack = tmp_path / "packs" / "notes"
    pack.mkdir(parents=True)
    (pack / "ontology.yaml").write_text(
        (PACKS / "core" / "ontology.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (pack / "extraction.md").write_text("Notas.\n", encoding="utf-8")
    (pack / "pack.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "notes",
                "version": "0.1.0",
                "requires_parsers": {"markdown": ">=1,<2"},
                "ontology": "ontology.yaml",
                "extraction_prompt": "extraction.md",
                "parsers": [{"match": {"mime_type": "text/markdown"}, "use": "markdown"}],
            }
        ),
        encoding="utf-8",
    )
    return tmp_path / "packs"


# ------------------------------------------------------------------ database
#
# Tests that need Postgres take the ``db`` fixture. They run when
# BRAIN_TEST_DATABASE_URL points to a server where that user may create
# databases (``docker compose up -d`` and the URL in CONTRIBUTING.md), and are
# skipped otherwise. Each session gets its own database, migrated to head and
# dropped at the end; each test starts from empty tables.


TEST_DATABASE_URL_ENV = "BRAIN_TEST_DATABASE_URL"

if sys.platform == "win32":

    def pytest_asyncio_loop_factories(config: object, item: object) -> dict[str, object]:
        """psycopg's async mode needs the selector loop on Windows."""
        return {"selector": asyncio.SelectorEventLoop}


def _admin_dsn(url: str) -> str:
    u = make_url(url)
    return f"host={u.host} port={u.port or 5432} user={u.username} password={u.password} dbname={u.database}"


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    base = os.environ.get(TEST_DATABASE_URL_ENV)
    if not base:
        pytest.skip(f"set {TEST_DATABASE_URL_ENV} to run database tests")
    name = f"brain_test_{secrets.token_hex(4)}"
    with psycopg.connect(_admin_dsn(base), autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    url = (
        make_url(base)
        .set(database=name, drivername="postgresql+psycopg")
        .render_as_string(hide_password=False)
    )
    try:
        upgrade(url)
        yield url
    finally:
        with psycopg.connect(_admin_dsn(base), autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _truncate_all() -> str:
    names = ", ".join(t.name for t in reversed(metadata.sorted_tables))
    return f"TRUNCATE {names} RESTART IDENTITY CASCADE"


@pytest.fixture
def empty_database_url(database_url: str) -> str:
    """For synchronous tests (the CLI): the session database with empty tables."""
    with psycopg.connect(_admin_dsn(database_url), autocommit=True) as conn:
        conn.execute(_truncate_all())
    return database_url


@pytest.fixture
async def db(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_engine(database_url)
    async with engine.begin() as conn:
        await conn.execute(text(_truncate_all()))
    try:
        yield engine
    finally:
        await engine.dispose()
