"""Evaluation sets: the model, the checks against the corpus, the runner and the CLI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy.ext.asyncio import AsyncEngine

from company_brain.blobs import LocalBlobStore
from company_brain.cli import main
from company_brain.deps import Deps
from company_brain.errors import BrainError, ConfigError
from company_brain.evals import (
    NO_ANSWER,
    QUESTION_TYPES,
    EvalSet,
    check_eval_set,
    corpus_files,
    load_eval_set,
)
from company_brain.evals.run import eval_brain, run_eval
from company_brain.ingest.worker import Worker
from company_brain.packs.cache import PackCache
from company_brain.packs.loader import PackRepository
from company_brain.parsers.registry import discover_parsers
from company_brain.retrieval.lexical import lexical_search

SALES_EVAL = Path(__file__).resolve().parent.parent / "domain-packs" / "sales" / "eval"

CORPUS = {
    "a/precios.md": "# Tarifas\n\n## Hora de técnico\n\nLa hora de técnico cuesta sesenta euros.\n",
    "b/clientes.md": (
        "# Clientes\n\n## Ventolera\n\nVentolera del Cierzo tiene veinticuatro aerogeneradores.\n"
    ),
    "c/otros.md": "# Varios\n\nNada que ver con nada.\n",
}
QUESTIONS: dict[str, Any] = {
    "language": "spanish",
    "questions": [
        {"id": "q1", "type": "factual", "question": "¿Cuánto cuesta la hora de técnico?",
         "expected": "Sesenta euros.", "must_cite": ["a/precios.md"]},
        {"id": "q2", "type": "relacional", "question": "¿Cuántos aerogeneradores tiene Ventolera?",
         "expected": "Veinticuatro.", "must_cite": ["b/clientes.md"]},
        {"id": "q3", "type": "agregada", "question": "¿Qué dice el informe trimestral?",
         "expected": "Nada.", "must_cite": ["c/otros.md"]},
        {"id": "q4", "type": "negativa", "question": "¿Quién ganó la liga?", "expected": NO_ANSWER},
        {"id": "q5", "type": "permisos", "question": "¿Cuánto cuesta la hora?", "expected": NO_ANSWER,
         "ask_as": "becario", "must_not_cite": ["a/precios.md"]},
    ],
}  # fmt: skip


def _write_eval(
    directory: Path, questions: dict[str, Any] = QUESTIONS, corpus: dict[str, str] = CORPUS
) -> Path:
    for rel, content in corpus.items():
        path = directory / "corpus" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    path = directory / "questions.yaml"
    path.write_text(yaml.safe_dump(questions, allow_unicode=True), encoding="utf-8")
    return path


# ------------------------------------------------------------------ the sales set


def test_the_sales_set_agrees_with_its_corpus() -> None:
    eval_set = load_eval_set(SALES_EVAL / "questions.yaml")
    assert check_eval_set(eval_set, SALES_EVAL / eval_set.corpus) == []
    assert 30 <= len(eval_set.questions) <= 50
    assert set(eval_set.counts()) == set(QUESTION_TYPES)
    assert eval_set.language == "spanish"


def test_every_document_of_the_sales_corpus_is_cited_or_is_a_distractor_on_purpose() -> None:
    eval_set = load_eval_set(SALES_EVAL / "questions.yaml")
    cited = {p for q in eval_set.questions for p in (*q.must_cite, *q.must_not_cite)}
    uncited = set(corpus_files(SALES_EVAL / "corpus")) - cited
    # Background documents: context for answers, never the source of one.
    assert uncited == {
        "competencia/grupo-revisa.md",
        "competencia/mantelec-norte.md",
        "ofertas/OF-2026-118-acme-v1.md",
        "producto/tarifas-2026.md",
        "reuniones/helios-2026-10-21.md",
    }


# ------------------------------------------------------------------ model


def _question(**changes: Any) -> dict[str, Any]:
    return {
        "id": "q1",
        "type": "factual",
        "question": "¿?",
        "expected": "Sí.",
        "must_cite": ["a.md"],
    } | changes


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"must_cite": []}, "list them in must_cite"),
        ({"expected": NO_ANSWER}, "cannot cite anything"),
        ({"type": "negativa"}, "expects NO_SABE"),
        ({"type": "permisos"}, "says who asks"),
        ({"must_not_cite": ["a.md"]}, "both cited and forbidden"),
        ({"must_cite": ["../fuera.md"]}, "paths inside the corpus"),
        ({"must_cite": ["a\\b.md"]}, "paths inside the corpus"),
        ({"type": "opinion"}, "type"),
        ({"id": "Q 1"}, "id"),
    ],
)
def test_question_rejections(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        EvalSet.model_validate({"questions": [_question(**changes)]})


def test_set_rejections(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="repeat"):
        EvalSet.model_validate({"questions": [_question(), _question()]})
    with pytest.raises(ValueError, match="text search"):
        EvalSet.model_validate({"language": "klingon", "questions": [_question()]})
    bad = tmp_path / "questions.yaml"
    bad.write_text("questions: [", encoding="utf-8")
    with pytest.raises(ConfigError, match="invalid"):
        load_eval_set(bad)
    with pytest.raises(ConfigError, match="cannot read"):
        load_eval_set(tmp_path / "missing.yaml")


def test_check_against_the_corpus(tmp_path: Path) -> None:
    corpus = {**CORPUS, "d/precios.md": "otra vez"}
    questions = {**QUESTIONS, "questions": [*QUESTIONS["questions"], _question(id="q9", must_cite=["z.md"])]}
    path = _write_eval(tmp_path, questions, corpus)
    eval_set = load_eval_set(path)
    assert check_eval_set(eval_set, tmp_path / "corpus") == [
        "file name 'precios.md' repeats in the corpus",
        "q9: z.md is not in the corpus",
    ]
    assert check_eval_set(eval_set, tmp_path / "nowhere") == [
        f"corpus directory {tmp_path / 'nowhere'} does not exist"
    ]


# ------------------------------------------------------------------ runner (Postgres)


@pytest.fixture
def worker(db: AsyncEngine, packs_root: Path, tmp_path: Path) -> Worker:
    packs = PackCache(PackRepository(packs_root).resolve, discover_parsers({"brain-parser-markdown"}), Deps())
    return Worker(db, LocalBlobStore(tmp_path / "blobs"), packs, worker_id="test")


async def test_run_ingests_the_corpus_and_scores_retrieval(
    db: AsyncEngine, worker: Worker, tmp_path: Path
) -> None:
    path = _write_eval(tmp_path)
    eval_set = load_eval_set(path)
    files = corpus_files(tmp_path / "corpus")
    summary, report = await run_eval(
        db, worker.blobs, worker, eval_set, files, pack="minis", ingest_pack_ref="notes@0.1.0", k=1
    )
    assert (summary.queued, summary.unchanged, summary.removed, summary.jobs) == (3, 0, 0, 3)
    assert "3 queued" in str(summary)

    by_id = {r.id: r for r in report.results}
    assert by_id["q1"].recall == 1.0 and by_id["q1"].reciprocal_rank == 1.0
    assert by_id["q1"].found == ("precios.md",)
    assert by_id["q2"].recall == 1.0
    assert by_id["q3"].recall == 0.0 and by_id["q3"].reciprocal_rank == 0.0
    assert by_id["q4"].skipped_because == "needs an agent to answer"
    assert by_id["q5"].skipped_because == "needs document permissions"
    overall = report.by_type()["all"]
    assert (overall.questions, overall.scored) == (5, 3)
    assert overall.recall == pytest.approx(2 / 3)
    assert report.by_type()["negativa"].recall is None
    assert report.as_dict()["summary"]["factual"]["found_all"] == 1.0

    # Again: nothing to do. Then a document leaves the corpus and the brain.
    summary, _ = await run_eval(
        db, worker.blobs, worker, eval_set, files, pack="minis", ingest_pack_ref="notes@0.1.0"
    )
    assert (summary.queued, summary.unchanged, summary.jobs) == (0, 3, 0)
    del files["c/otros.md"]
    questions = {**QUESTIONS, "questions": [q for q in QUESTIONS["questions"] if q["id"] != "q3"]}
    summary, _ = await run_eval(
        db,
        worker.blobs,
        worker,
        EvalSet.model_validate(questions),
        files,
        pack="minis",
        ingest_pack_ref="notes@0.1.0",
    )
    assert (summary.removed, summary.jobs) == (1, 1)
    async with db.connect() as conn:
        assert await lexical_search(conn, brain_id="br_eval_minis", query="nada") == []


async def test_a_document_that_does_not_ingest_fails_the_run(
    db: AsyncEngine, worker: Worker, tmp_path: Path
) -> None:
    path = _write_eval(tmp_path, corpus={**CORPUS, "x/escaneo.pdf": "%PDF-1.7"})
    with pytest.raises(BrainError, match=r"not ingested: escaneo\.pdf"):
        await run_eval(
            db,
            worker.blobs,
            worker,
            load_eval_set(path),
            corpus_files(tmp_path / "corpus"),
            pack="minis",
            ingest_pack_ref="notes@0.1.0",
        )


async def test_lexical_search(db: AsyncEngine, worker: Worker, tmp_path: Path) -> None:
    path = _write_eval(tmp_path)
    await run_eval(
        db,
        worker.blobs,
        worker,
        load_eval_set(path),
        corpus_files(tmp_path / "corpus"),
        pack="minis",
        ingest_pack_ref="notes@0.1.0",
    )
    async with db.connect() as conn:
        # Any word is enough, stemmed with the brain's language.
        hits = await lexical_search(
            conn, brain_id="br_eval_minis", query="precio del técnico o eólica de Ventolera"
        )
        assert {h.item_name for h in hits} == {"precios.md", "clientes.md"}
        assert hits[0].rank >= hits[-1].rank
        assert hits[0].heading_path
        assert await lexical_search(conn, brain_id="br_eval_minis", query="de la que y") == []
        assert await lexical_search(conn, brain_id="br_eval_minis", query="técnico's \\ cuesta") != []
        with pytest.raises(ConfigError, match="unknown brain"):
            await lexical_search(conn, brain_id="br_nope", query="x")


def test_eval_brain() -> None:
    brain = eval_brain("sales-eu", "notes@0.1.0", "spanish")
    assert (brain.id, brain.sources[0].id, brain.pack) == (
        "br_eval_sales_eu",
        "src_eval_sales_eu",
        "notes@0.1.0",
    )


# ------------------------------------------------------------------ CLI


def test_cli_check(packs_copy: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["eval", "check", "--packs", str(packs_copy)]) == 0
    out = capsys.readouterr().out
    assert "ok   sales: 44 questions" in out and "1 of 1 evaluation sets pass" in out

    assert main(["eval", "check", "core", "--packs", str(packs_copy)]) == 1
    assert "no evaluation set" in capsys.readouterr().out
    assert main(["eval", "check", "nope", "--packs", str(packs_copy)]) == 1

    questions = packs_copy / "sales" / "eval" / "questions.yaml"
    questions.write_text(
        questions.read_text(encoding="utf-8").replace("crm/brezo-consultoria-2027.md", "crm/brezo.md"),
        encoding="utf-8",
    )
    assert main(["eval", "check", "--packs", str(packs_copy)]) == 1
    assert "q024: crm/brezo.md is not in the corpus" in capsys.readouterr().out
    questions.write_text("questions: []\n", encoding="utf-8")
    assert main(["eval", "check", "sales", "--packs", str(packs_copy)]) == 1


def test_cli_run(
    empty_database_url: str,
    packs_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("BRAIN_DATABASE_URL", empty_database_url)
    monkeypatch.setenv("BRAIN_BLOB_DIR", str(tmp_path / "blobs"))
    _write_eval(packs_root / "notes" / "eval")
    allowed = tmp_path / "allowed.yaml"
    allowed.write_text("distributions: [brain-parser-markdown]\n", encoding="utf-8")
    report = tmp_path / "report.json"
    common = ["--packs", str(packs_root), "--allowed", str(allowed)]

    assert main(["eval", "run", "notes", "-k", "2", "--json", str(report), *common]) == 0
    out = capsys.readouterr().out
    assert "corpus: 3 queued" in out
    assert "lexical baseline of notes (corpus ingested with notes@0.1.0), first 2 documents" in out
    assert "q3 agregada" in out and "not found: otros.md" in out
    assert "not scored, needs an agent to answer: q4" in out
    assert json.loads(report.read_text(encoding="utf-8"))["summary"]["all"]["scored"] == 3

    nothing = tmp_path / "none.yaml"
    nothing.write_text("distributions: []\n", encoding="utf-8")
    assert main(["eval", "run", "notes", "--packs", str(packs_root), "--allowed", str(nothing)]) == 1
    assert "cannot ingest with the installed parsers; --ingest-with" in capsys.readouterr().err
    assert main(["eval", "run", "notes", "--ingest-with", "nope", *common]) == 1

    (packs_root / "notes" / "eval" / "corpus" / "a" / "precios.md").unlink()
    assert main(["eval", "run", "notes", *common]) == 1
    assert "does not agree with its corpus" in capsys.readouterr().err

    (packs_root / "notes" / "eval" / "corpus" / "a" / "precios.md").write_text("# X\n\nx\n", encoding="utf-8")
    (packs_root / "notes" / "eval" / "corpus" / "z.pdf").write_bytes(b"%PDF-1.7")
    assert main(["eval", "run", "notes", *common]) == 1
    assert "not ingested: z.pdf" in capsys.readouterr().err
