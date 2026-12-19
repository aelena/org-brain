"""Upload → queue → worker → episodes and chunks, against Postgres and the real markdown parser."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
import yaml
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine

from company_brain.blobs import LocalBlobStore, blob_key
from company_brain.cli import main
from company_brain.config import apply_config
from company_brain.config.model import BrainConfig
from company_brain.connectors.upload import item_id, remove_upload, upload
from company_brain.db.tables import chunks, episodes, jobs, source_items
from company_brain.deps import Deps
from company_brain.errors import BrainError, RejectedError
from company_brain.ingest.worker import Worker
from company_brain.jobs import claim, enqueue, fail, requeue_stale
from company_brain.packs.cache import PackCache
from company_brain.packs.loader import PackRepository
from company_brain.parsers.registry import discover_parsers

ROOT = Path(__file__).resolve().parent.parent
DOC_V1 = "# Propuesta\n\n## Alcance\n\nInstalación en tres sedes.\n\n## Precio\n\nCuarenta mil euros.\n"
DOC_V2 = DOC_V1.replace("Cuarenta mil", "Treinta y ocho mil")
DOC_V3 = "# Propuesta\n\n## Alcance\n\nInstalación en tres sedes.\n"


@pytest.fixture
def packs_root(tmp_path: Path) -> Path:
    """A pack with no imports that compiles with the markdown parser alone."""
    pack = tmp_path / "packs" / "notes"
    pack.mkdir(parents=True)
    (pack / "ontology.yaml").write_text(
        (ROOT / "domain-packs" / "core" / "ontology.yaml").read_text(encoding="utf-8"), encoding="utf-8"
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


BRAIN = BrainConfig.model_validate(
    {
        "id": "br_notes",
        "name": "Notes",
        "pack": "notes@0.1.0",
        "language": "spanish",
        "sources": [
            {"id": "src_notes_upload", "name": "Uploads", "type": "upload",
             "filters": {"extensions": [".md", ".pdf"], "max_file_size_mb": 0.001}},
            {"id": "src_notes_off", "name": "Off", "type": "upload", "state": "disabled"},
        ],
    }
)  # fmt: skip


@pytest.fixture
async def setup(db: AsyncEngine, packs_root: Path, tmp_path: Path) -> tuple[LocalBlobStore, Worker]:
    await apply_config(db, [BRAIN])
    blobs = LocalBlobStore(tmp_path / "blobs")
    packs = PackCache(PackRepository(packs_root).resolve, discover_parsers({"brain-parser-markdown"}), Deps())
    return blobs, Worker(db, blobs, packs, worker_id="test")


async def _upload(db: AsyncEngine, blobs: LocalBlobStore, name: str, body: str) -> str:
    async with db.begin() as conn:
        result = await upload(
            conn,
            blobs,
            brain_id="br_notes",
            source_id="src_notes_upload",
            filename=name,
            content=body.encode(),
        )
    return result.status


async def _active(db: AsyncEngine) -> list[str]:
    async with db.connect() as conn:
        rows = await conn.execute(
            select(episodes.c.section_key).where(episodes.c.state == "active").order_by(episodes.c.ordinal)
        )
        return list(rows.scalars())


async def test_upload_ingest_edit_remove(db: AsyncEngine, setup: tuple[LocalBlobStore, Worker]) -> None:
    blobs, worker = setup
    assert await _upload(db, blobs, "propuesta.md", DOC_V1) == "queued"
    assert await _upload(db, blobs, "propuesta.md", DOC_V1) == "already_queued"
    outcome = await worker.run_once()
    assert outcome is not None and outcome.status == "done"
    assert outcome.result["created"] == 3 and outcome.result["chunked"] == 3
    assert await worker.run_once() is None
    assert await _active(db) == ["propuesta", "propuesta/alcance", "propuesta/precio"]

    assert await _upload(db, blobs, "propuesta.md", DOC_V1) == "unchanged"
    assert await worker.run_once() is None

    assert await _upload(db, blobs, "propuesta.md", DOC_V2) == "queued"
    outcome = await worker.run_once()
    assert outcome is not None
    assert (outcome.result["kept"], outcome.result["superseded"], outcome.result["created"]) == (2, 1, 1)
    async with db.connect() as conn:
        hit = await conn.scalar(
            select(func.count()).where(chunks.c.tsv.op("@@")(text("plainto_tsquery('spanish', 'treinta')")))
        )
        old = await conn.scalar(
            select(func.count()).where(chunks.c.tsv.op("@@")(text("plainto_tsquery('spanish', 'cuarenta')")))
        )
    assert (hit, old) == (1, 0), "the old price is no longer searchable"

    assert await _upload(db, blobs, "propuesta.md", DOC_V3) == "queued"
    await worker.run_once()
    assert await _active(db) == ["propuesta", "propuesta/alcance"]

    async with db.begin() as conn:
        removed = await remove_upload(
            conn, brain_id="br_notes", source_id="src_notes_upload", filename="propuesta.md"
        )
        missing = await remove_upload(
            conn, brain_id="br_notes", source_id="src_notes_upload", filename="nope.md"
        )
    assert (removed.status, missing.status) == ("queued", "not_found")
    outcome = await worker.run_once()
    assert outcome is not None and outcome.result["action"] == "removed"
    assert await _active(db) == []
    async with db.connect() as conn:
        assert await conn.scalar(select(func.count()).select_from(chunks)) == 0

    assert await _upload(db, blobs, "propuesta.md", DOC_V3) == "queued", "re-uploading brings it back"
    await worker.run_once()
    assert await _active(db) == ["propuesta", "propuesta/alcance"]


async def test_a_job_for_a_document_that_changed_meanwhile_writes_nothing(
    db: AsyncEngine, setup: tuple[LocalBlobStore, Worker], monkeypatch: pytest.MonkeyPatch
) -> None:
    blobs, worker = setup
    await _upload(db, blobs, "a.md", DOC_V1)
    read = blobs.get

    async def read_then_change(key: str) -> bytes:
        content = await read(key)
        await _upload(db, blobs, "a.md", DOC_V2)  # lands while job 1 parses
        return content

    monkeypatch.setattr(blobs, "get", read_then_change)
    outcome = await worker.run_once()
    assert outcome is not None and outcome.result["action"] == "stale"
    assert await _active(db) == []
    monkeypatch.setattr(blobs, "get", read)
    outcome = await worker.run_once()
    assert outcome is not None and outcome.result["action"] == "ingested"


async def test_a_failing_job_does_not_requeue_over_a_newer_one(
    db: AsyncEngine, setup: tuple[LocalBlobStore, Worker]
) -> None:
    async with db.begin() as conn:
        await enqueue(conn, "ingest_item", {"item_id": "it_x"}, dedupe_key="it_x")
        running = await claim(conn, "w1")
        assert running is not None
        newer = await enqueue(conn, "ingest_item", {"item_id": "it_x"}, dedupe_key="it_x")
        assert await fail(conn, running, "boom") is False
        row = (await conn.execute(select(jobs.c.status, jobs.c.error).where(jobs.c.id == running.id))).one()
        assert row.status == "error" and f"job {newer} is queued" in row.error

        await conn.execute(
            update(jobs)
            .where(jobs.c.id == newer)
            .values(status="running", locked_at=func.now() - timedelta(hours=1))
        )
        await enqueue(conn, "ingest_item", {"item_id": "it_x"}, dedupe_key="it_x")
        assert await requeue_stale(conn, timedelta(minutes=30)) == 1
        assert await conn.scalar(select(jobs.c.status).where(jobs.c.id == newer)) == "error"


async def test_uploads_are_checked(db: AsyncEngine, setup: tuple[LocalBlobStore, Worker]) -> None:
    blobs, _ = setup

    async def attempt(
        name: str, body: bytes, source: str = "src_notes_upload", brain: str = "br_notes"
    ) -> str:
        with pytest.raises(RejectedError) as info:
            async with db.begin() as conn:
                await upload(conn, blobs, brain_id=brain, source_id=source, filename=name, content=body)
        return info.value.reason

    assert await attempt("a.docx", b"x") == "unsupported_extension"
    assert await attempt("big.md", b"x" * 2000) == "file_too_large"
    assert await attempt("empty.md", b"") == "empty_file"
    assert await attempt("a.md", b"x", source="src_notes_off") == "source_disabled"
    assert await attempt("a.md", b"x", source="src_nope") == "unknown_source"
    assert await attempt("a.md", b"x", brain="br_other") == "unknown_source"
    assert await attempt("..", b"x") == "invalid_name"
    async with db.begin() as conn:
        result = await upload(
            conn,
            blobs,
            brain_id="br_notes",
            source_id="src_notes_upload",
            filename="C:\\x\\..\\n.md",
            content=b"# n",
        )
    assert result.name == "n.md" and result.item_id == item_id("src_notes_upload", "n.md")


async def test_failures_retry_then_stop(db: AsyncEngine, setup: tuple[LocalBlobStore, Worker]) -> None:
    blobs, worker = setup
    await _upload(db, blobs, "a.md", DOC_V1)
    async with db.begin() as conn:
        await conn.execute(update(source_items).values(blob_key="br_notes/src_notes_upload/missing.md"))
        await conn.execute(update(jobs).values(max_attempts=2))
    first = await worker.run_once()
    assert first is not None and first.status == "retry"
    async with db.begin() as conn:
        await conn.execute(update(jobs).values(run_after=func.now()))
    second = await worker.run_once()
    assert second is not None and second.status == "error"
    async with db.connect() as conn:
        row = (await conn.execute(select(jobs))).one()
    assert (row.status, row.attempts) == ("error", 2) and "not found" in row.error


async def test_no_parser_fails_without_retrying(
    db: AsyncEngine, setup: tuple[LocalBlobStore, Worker]
) -> None:
    blobs, worker = setup
    async with db.begin() as conn:
        await upload(
            conn,
            blobs,
            brain_id="br_notes",
            source_id="src_notes_upload",
            filename="a.pdf",
            content=b"%PDF-1.4",
        )
    outcome = await worker.run_once()
    assert outcome is not None and outcome.status == "error" and "no parser" in outcome.result["error"]


async def test_queue_mechanics(db: AsyncEngine) -> None:
    async with db.begin() as conn:
        first = await enqueue(conn, "k", {}, dedupe_key="x")
        assert await enqueue(conn, "k", {}, dedupe_key="x") is None
        assert await enqueue(conn, "k", {}) is not None
        job = await claim(conn, "w1")
        assert job is not None and job.id == first
        assert await enqueue(conn, "k", {}, dedupe_key="x") is not None, "one may queue while one runs"
        await conn.execute(
            update(jobs).where(jobs.c.id == first).values(locked_at=func.now() - timedelta(hours=2))
        )
        assert await requeue_stale(conn, timedelta(minutes=30)) == 1
        status = await conn.scalar(select(jobs.c.status).where(jobs.c.id == first))
        assert status == "error", "the job queued meanwhile does the work"
        lone = await enqueue(conn, "k", {}, dedupe_key="lone")
        await claim(conn, "w1")  # the keyless job
        await claim(conn, "w1")  # the twin
        stale = await claim(conn, "w1")
        assert stale is not None and stale.id == lone
        await conn.execute(
            update(jobs).where(jobs.c.id == lone).values(locked_at=func.now() - timedelta(hours=2))
        )
        assert await requeue_stale(conn, timedelta(minutes=30)) == 1
        assert await conn.scalar(select(jobs.c.status).where(jobs.c.id == lone)) == "queued"
        job = await claim(conn, "w1")
        assert job is not None
        assert await fail(conn, job, "boom", retry=False) is False


async def test_unknown_job_kind(db: AsyncEngine, setup: tuple[LocalBlobStore, Worker]) -> None:
    _, worker = setup
    async with db.begin() as conn:
        await enqueue(conn, "mystery", {"item_id": "x"})
    outcome = await worker.run_once()
    assert outcome is not None and outcome.status == "error"


async def test_blob_store(tmp_path: Path) -> None:
    store = LocalBlobStore(tmp_path)
    key = blob_key("br_a", "src_b", "ab" * 32, ".MD")
    assert key.endswith(".md")
    await store.put(key, b"one")
    await store.put(key, b"one")
    assert await store.get(key) == b"one"
    for bad in ("../x", "a/../../x", "/abs", "a//b", ""):
        with pytest.raises(BrainError, match="invalid blob key"):
            await store.get(bad)
    with pytest.raises(BrainError, match="not found"):
        await store.get("br_a/none")


def test_cli_upload_and_worker(
    empty_database_url: str,
    packs_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("BRAIN_DATABASE_URL", empty_database_url)
    monkeypatch.setenv("BRAIN_BLOB_DIR", str(tmp_path / "blobs"))
    config = tmp_path / "brains"
    config.mkdir()
    (config / "br_notes.yaml").write_text(yaml.safe_dump(BRAIN.model_dump(mode="json")), encoding="utf-8")
    assert main(["config", "apply", str(config), "--packs", str(packs_root), "--apply"]) == 0
    doc = tmp_path / "propuesta.md"
    doc.write_text(DOC_V1, encoding="utf-8")
    other = tmp_path / "x.docx"
    other.write_bytes(b"x")
    assert main(["upload", "add", "br_notes", "src_notes_upload", str(doc), str(other)]) == 1
    out, err = capsys.readouterr()
    assert "queued" in out and "FAIL" in err

    allowed = tmp_path / "allowed.yaml"
    allowed.write_text("distributions: [brain-parser-markdown]\n", encoding="utf-8")
    assert main(["worker", "--packs", str(packs_root), "--allowed", str(allowed), "--max-jobs", "5"]) == 0
    assert "created 3" in capsys.readouterr().out
    assert main(["upload", "remove", "br_notes", "src_notes_upload", "propuesta.md"]) == 0
    assert main(["worker", "--packs", str(packs_root), "--allowed", str(allowed)]) == 0
    assert "action removed" in capsys.readouterr().out

    monkeypatch.delenv("BRAIN_DATABASE_URL")
    assert main(["upload", "add", "br_notes", "src_notes_upload", str(doc)]) == 1
    assert main(["worker"]) == 1
