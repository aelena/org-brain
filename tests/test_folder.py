"""Folder sources: config, scanning, and sync → worker → removal against Postgres."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from company_brain.blobs import LocalBlobStore
from company_brain.cli import main
from company_brain.config import apply_config
from company_brain.config.model import BrainConfig, SourceConfig
from company_brain.connectors import folder as folder_mod
from company_brain.connectors.folder import scan_folder, sync_folder
from company_brain.connectors.upload import upload
from company_brain.db.tables import episodes, jobs, source_items
from company_brain.deps import Deps
from company_brain.errors import RejectedError
from company_brain.ingest.worker import Worker
from company_brain.packs.cache import PackCache
from company_brain.packs.loader import PackRepository
from company_brain.parsers.registry import discover_parsers

DOC = "# Nota\n\n## Uno\n\nPrimera parte.\n\n## Dos\n\nSegunda parte.\n"


def _write(path: Path, text: str, *, mtime: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if mtime is not None:
        os.utime(path, ns=(mtime, mtime))


def _brain(folder: Path, **target: object) -> BrainConfig:
    return BrainConfig.model_validate(
        {
            "id": "br_files",
            "name": "Files",
            "pack": "notes@0.1.0",
            "sources": [
                {
                    "id": "src_files_folder",
                    "name": "Folder",
                    "type": "folder",
                    "target": {"path": str(folder), **target},
                    "filters": {"extensions": [".md"], "max_file_size_mb": 0.001},
                }
            ],
        }
    )


@pytest.mark.parametrize(
    ("target", "message"),
    [
        ({}, "needs target.path"),
        ({"path": "  "}, "needs target.path"),
        ({"path": "x", "recursive": "yes"}, "true or false"),
        ({"path": "x", "exclude": "*.tmp"}, "list of glob"),
        ({"path": "x", "site": "y"}, "not used by folder"),
    ],
)
def test_folder_target_is_checked(target: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        SourceConfig.model_validate({"id": "src_ff", "name": "F", "type": "folder", "target": target})


def test_scan(tmp_path: Path) -> None:
    for rel in (
        "a.md",
        "sub/b.md",
        "sub/deep/c.md",
        ".hidden.md",
        ".git/d.md",
        "~$lock.md",
        "archive/old.md",
    ):
        _write(tmp_path / rel, "x")
    files, errors = scan_folder(tmp_path, exclude=("archive/*",))
    assert [f.origin_id for f in files] == ["a.md", "sub/b.md", "sub/deep/c.md"]
    assert errors == []
    flat, _ = scan_folder(tmp_path, recursive=False)
    assert [f.origin_id for f in flat] == ["a.md"]
    with pytest.raises(RejectedError, match="not a directory"):
        scan_folder(tmp_path / "nowhere")


@pytest.fixture
def worker(db: AsyncEngine, packs_root: Path, tmp_path: Path) -> Worker:
    packs = PackCache(PackRepository(packs_root).resolve, discover_parsers({"brain-parser-markdown"}), Deps())
    return Worker(db, LocalBlobStore(tmp_path / "blobs"), packs, worker_id="test")


async def _drain(worker: Worker) -> list[str]:
    statuses = []
    while (outcome := await worker.run_once()) is not None:
        statuses.append(outcome.status)
    return statuses


async def _items(db: AsyncEngine) -> dict[str, str]:
    async with db.connect() as conn:
        rows = await conn.execute(select(source_items.c.origin_id, source_items.c.state))
        return dict(rows.tuples().all())


async def test_sync_follows_the_folder(db: AsyncEngine, worker: Worker, tmp_path: Path) -> None:
    root = tmp_path / "docs"
    _write(root / "a.md", DOC, mtime=1_000_000_000_000_000_000)
    _write(root / "sub" / "b.md", DOC.replace("Primera", "Otra"), mtime=1_000_000_000_000_000_000)
    _write(root / "big.md", "x" * 2000)
    _write(root / "image.png", "not really")
    await apply_config(db, [_brain(root)])
    blobs = worker.blobs

    first = await sync_folder(db, blobs, brain_id="br_files", source_id="src_files_folder")
    assert first.queued == ["a.md", "sub/b.md"]
    assert sorted(name for name, _ in first.skipped) == ["big.md", "image.png"]
    assert await _drain(worker) == ["done", "done"]

    again = await sync_folder(db, blobs, brain_id="br_files", source_id="src_files_folder")
    assert (again.queued, again.unchanged, again.removed) == ([], 2, [])

    # Same bytes, new modification time: read and hashed, but nothing to ingest.
    _write(root / "a.md", DOC, mtime=1_100_000_000_000_000_000)
    # Changed bytes: queued.
    _write(root / "sub" / "b.md", DOC.replace("Segunda", "Tercera"), mtime=1_100_000_000_000_000_000)
    touched = await sync_folder(db, blobs, brain_id="br_files", source_id="src_files_folder")
    assert (touched.queued, touched.unchanged) == (["sub/b.md"], 1)
    assert await _drain(worker) == ["done"]
    async with db.connect() as conn:
        superseded = await conn.scalar(select(episodes.c.id).where(episodes.c.state == "superseded").limit(1))
    assert superseded is not None

    # An incomplete scan removes nothing.
    (root / "a.md").unlink()
    real_scan = folder_mod.scan_folder

    def broken(*args: object, **kwargs: object) -> tuple[list[folder_mod.FolderFile], list[tuple[str, str]]]:
        files, _ = real_scan(*args, **kwargs)  # type: ignore[arg-type]
        return files, [("sub", "Permission denied")]

    folder_mod.scan_folder = broken  # type: ignore[assignment]
    try:
        partial = await sync_folder(db, blobs, brain_id="br_files", source_id="src_files_folder")
    finally:
        folder_mod.scan_folder = real_scan
    assert partial.removals_skipped and partial.removed == []
    assert (await _items(db))["a.md"] == "active"

    gone = await sync_folder(db, blobs, brain_id="br_files", source_id="src_files_folder")
    assert gone.removed == ["a.md"]
    assert await _drain(worker) == ["done"]
    assert await _items(db) == {"a.md": "removed", "sub/b.md": "active"}
    async with db.connect() as conn:
        queued = await conn.scalar(select(jobs.c.id).where(jobs.c.status == "queued"))
    assert queued is None


async def test_missing_folder_and_wrong_type(db: AsyncEngine, worker: Worker, tmp_path: Path) -> None:
    await apply_config(db, [_brain(tmp_path / "not-there")])
    with pytest.raises(RejectedError, match="not a directory"):
        await sync_folder(db, worker.blobs, brain_id="br_files", source_id="src_files_folder")
    async with db.begin() as conn:
        with pytest.raises(RejectedError, match="not upload") as exc:
            await upload(
                conn,
                worker.blobs,
                brain_id="br_files",
                source_id="src_files_folder",
                filename="a.md",
                content=b"x",
            )
    assert exc.value.reason == "wrong_source_type"


def test_cli_sync(
    empty_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("BRAIN_DATABASE_URL", empty_database_url)
    monkeypatch.setenv("BRAIN_BLOB_DIR", str(tmp_path / "blobs"))
    monkeypatch.setenv("BRAIN_TEST_DOCS", str(tmp_path / "docs"))
    assert main(["sync"]) == 1
    assert "no enabled folder sources" in capsys.readouterr().err

    _write(tmp_path / "docs" / "a.md", DOC)
    brains = tmp_path / "brains"
    brains.mkdir()
    (brains / "br_files.yaml").write_text(
        "id: br_files\nname: Files\npack: notes@0.1.1\nsources:\n"
        "  - id: src_files_folder\n    name: Folder\n    type: folder\n"
        "    target:\n      path: ${BRAIN_TEST_DOCS}\n",
        encoding="utf-8",
    )
    code = main(["config", "apply", str(brains), "--apply"])
    assert code == 0, capsys.readouterr()
    capsys.readouterr()
    assert main(["sync", "br_files", "-v"]) == 0
    out = capsys.readouterr().out
    assert "br_files/src_files_folder: 1 queued, 0 unchanged" in out
    assert "queued   a.md" in out
