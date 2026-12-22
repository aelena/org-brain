"""``brain status``: counts per brain after a real upload and ingestion."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from company_brain.blobs import LocalBlobStore
from company_brain.cli import main
from company_brain.config import apply_config
from company_brain.config.model import BrainConfig
from company_brain.connectors.upload import remove_upload, upload
from company_brain.deps import Deps
from company_brain.ingest.worker import Worker
from company_brain.jobs import claim, enqueue, fail
from company_brain.packs.cache import PackCache
from company_brain.packs.loader import PackRepository
from company_brain.parsers.registry import discover_parsers
from company_brain.status import collect_status

DOC = "# Propuesta\n\n## Alcance\n\nInstalación en tres sedes.\n\n## Precio\n\nCuarenta mil euros.\n"

BRAINS = [
    BrainConfig.model_validate(
        {
            "id": brain_id,
            "name": brain_id.title(),
            "pack": "notes@0.1.0",
            "sources": [{"id": f"src_{brain_id}", "name": "Uploads", "type": "upload"}],
        }
    )
    for brain_id in ("br_alpha", "br_beta")
]


async def _upload(db: AsyncEngine, blobs: LocalBlobStore, brain: str, name: str) -> None:
    async with db.begin() as conn:
        await upload(
            conn, blobs, brain_id=brain, source_id=f"src_{brain}", filename=name, content=DOC.encode()
        )


async def test_counts(db: AsyncEngine, packs_root: Path, tmp_path: Path) -> None:
    await apply_config(db, BRAINS)
    blobs = LocalBlobStore(tmp_path / "blobs")
    packs = PackCache(PackRepository(packs_root).resolve, discover_parsers({"brain-parser-markdown"}), Deps())
    worker = Worker(db, blobs, packs, worker_id="test")

    await _upload(db, blobs, "br_alpha", "uno.md")
    await _upload(db, blobs, "br_alpha", "dos.md")
    async with db.connect() as conn:
        before = await collect_status(conn)
    a = before.brains[0]
    assert [b.id for b in before.brains] == ["br_alpha", "br_beta"]
    assert a.sources == 1
    assert a.items == {"active": 2, "removed": 0, "pending": 2}
    assert a.jobs["queued"] == 2
    assert before.oldest_queued_at is not None

    while await worker.run_once():
        pass
    async with db.begin() as conn:
        await remove_upload(conn, brain_id="br_alpha", source_id="src_br_alpha", filename="dos.md")
    while await worker.run_once():
        pass
    async with db.begin() as conn:
        await enqueue(conn, "nonsense", {}, brain_id="br_beta", max_attempts=1)
        job = await claim(conn, "test")
        assert job is not None
        await fail(conn, job, "boom\ntraceback")

    async with db.connect() as conn:
        after = await collect_status(conn)
        only_b = await collect_status(conn, "br_beta")
    a, b = after.brains
    assert a.items == {"active": 1, "removed": 1, "pending": 0}
    assert a.episodes == {"active": 3, "superseded": 0, "removed": 3}  # three sections per document
    assert a.chunks == 3
    assert a.chunks_pending == 0
    assert a.jobs["done"] == 3
    assert b.items == {"active": 0, "removed": 0, "pending": 0}
    assert b.jobs["error"] == 1
    assert after.jobs == {"queued": 0, "running": 0, "done": 3, "error": 1}
    assert after.oldest_queued_at is None
    assert [(e.kind, e.error) for e in after.recent_errors] == [("nonsense", "boom\ntraceback")]
    assert [x.id for x in only_b.brains] == ["br_beta"]
    assert only_b.jobs["done"] == 0


def test_cli_status(
    empty_database_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("BRAIN_DATABASE_URL", empty_database_url)
    assert main(["status"]) == 0
    assert "no brains" in capsys.readouterr().out
    assert main(["status", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["brains"] == [] and data["jobs"]["queued"] == 0
    assert main(["status", "br_missing"]) == 1
    assert "no brain br_missing" in capsys.readouterr().err


def test_cli_status_without_url(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.delenv("BRAIN_DATABASE_URL", raising=False)
    assert main(["status"]) == 1
    assert "BRAIN_DATABASE_URL" in capsys.readouterr().err
