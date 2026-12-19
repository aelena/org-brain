"""Run a pack's general evaluation set: ingest its corpus, then measure retrieval.

Phase 1 measures what can be measured without an agent: for each question with
documents to cite, how many of them the lexical search finds among the first
``k`` documents (source recall), whether it finds them all, and the reciprocal
rank of the first one. Questions that expect "I don't know" and questions about
permissions are listed as not scored, with the reason, until there is an agent
to answer and document permissions to enforce.

The corpus goes into a brain of its own, ``br_eval_<pack>``, through the
ordinary path (upload connector, queue, worker), so the evaluation exercises
the same code as production. Running it again only reprocesses what changed.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from company_brain.blobs import BlobStore
from company_brain.config import apply_config
from company_brain.config.model import BrainConfig
from company_brain.connectors.upload import remove_upload, upload
from company_brain.db.tables import source_items
from company_brain.errors import BrainError
from company_brain.evals.model import QUESTION_TYPES, EvalQuestion, EvalSet
from company_brain.ingest.worker import Worker
from company_brain.retrieval.lexical import lexical_search, rank_documents

logger = logging.getLogger(__name__)

CHUNKS_SEARCHED = 50
"""Chunks fetched per question before grouping them by document."""


def eval_brain(pack: str, ingest_pack_ref: str, language: str) -> BrainConfig:
    """The brain a pack's corpus is ingested into."""
    key = pack.replace("-", "_")
    return BrainConfig.model_validate(
        {
            "id": f"br_eval_{key}",
            "name": f"Evaluation of {pack}",
            "description": f"Corpus of the {pack} evaluation set. Written by brain eval run.",
            "pack": ingest_pack_ref,
            "language": language,
            "sources": [{"id": f"src_eval_{key}", "name": "Corpus", "type": "upload"}],
        }
    )


@dataclass(frozen=True)
class IngestSummary:
    queued: int = 0
    unchanged: int = 0
    removed: int = 0
    jobs: int = 0
    totals: dict[str, int] = field(default_factory=dict)

    def __str__(self) -> str:
        work = ", ".join(f"{k} {v}" for k, v in sorted(self.totals.items()) if v)
        return (
            f"corpus: {self.queued} queued, {self.unchanged} unchanged, {self.removed} removed;"
            f" {self.jobs} jobs{': ' + work if work else ''}"
        )


async def ingest_corpus(
    engine: AsyncEngine,
    blobs: BlobStore,
    worker: Worker,
    brain: BrainConfig,
    files: Mapping[str, bytes],
) -> IngestSummary:
    """Make the brain hold exactly ``files`` (by name), then run the queue until it is empty.

    Raises ``BrainError`` naming the documents that did not ingest.
    """
    source_id = brain.sources[0].id
    await apply_config(engine, [brain])
    queued = unchanged = removed = 0
    for name, content in files.items():
        async with engine.begin() as conn:
            result = await upload(
                conn, blobs, brain_id=brain.id, source_id=source_id, filename=name, content=content
            )
        if result.status == "unchanged":
            unchanged += 1
        else:
            queued += 1
    async with engine.begin() as conn:
        stale = (
            await conn.scalars(
                select(source_items.c.name).where(
                    source_items.c.source_id == source_id,
                    source_items.c.state == "active",
                    source_items.c.name.not_in(list(files)),
                )
            )
        ).all()
        for name in stale:
            await remove_upload(conn, brain_id=brain.id, source_id=source_id, filename=name)
            removed += 1

    jobs, totals, failed = 0, dict[str, int](), []
    while (outcome := await worker.run_once()) is not None:
        jobs += 1
        if outcome.status != "done":
            failed.append(f"job {outcome.job_id}: {outcome.result.get('error')}")
            continue
        for key, value in outcome.result.items():
            if isinstance(value, int) and key != "item_id":
                totals[key] = totals.get(key, 0) + value

    async with engine.connect() as conn:
        pending = (
            await conn.scalars(
                select(source_items.c.name).where(
                    source_items.c.source_id == source_id,
                    source_items.c.state == "active",
                    (source_items.c.ingested_at.is_(None))
                    | (source_items.c.ingested_at < source_items.c.modified_at),
                )
            )
        ).all()
    if pending or failed:
        detail = [*failed, *(f"not ingested: {n}" for n in sorted(pending))]
        raise BrainError("the corpus did not ingest:\n" + "\n".join(f"  - {d}" for d in detail))
    return IngestSummary(queued, unchanged, removed, jobs, totals)


@dataclass(frozen=True)
class QuestionResult:
    id: str
    type: str
    scored: bool
    skipped_because: str | None = None
    cited: tuple[str, ...] = ()
    found: tuple[str, ...] = ()
    """The first k documents, by file name."""
    recall: float | None = None
    reciprocal_rank: float | None = None


@dataclass(frozen=True)
class TypeSummary:
    questions: int
    scored: int
    recall: float | None
    found_all: float | None
    mrr: float | None


@dataclass(frozen=True)
class EvalReport:
    pack: str
    ingest_pack: str
    k: int
    results: tuple[QuestionResult, ...]

    def by_type(self) -> dict[str, TypeSummary]:
        groups: dict[str, list[QuestionResult]] = {}
        for r in self.results:
            groups.setdefault(r.type, []).append(r)
        ordered = {t: groups[t] for t in QUESTION_TYPES if t in groups}
        return {**{t: _summary(rs) for t, rs in ordered.items()}, "all": _summary(list(self.results))}

    def as_dict(self) -> dict[str, Any]:
        return {
            "pack": self.pack,
            "ingest_pack": self.ingest_pack,
            "k": self.k,
            "summary": {t: asdict(s) for t, s in self.by_type().items()},
            "questions": [asdict(r) for r in self.results],
        }


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _summary(results: list[QuestionResult]) -> TypeSummary:
    scored = [r for r in results if r.scored]
    return TypeSummary(
        questions=len(results),
        scored=len(scored),
        recall=_mean([r.recall or 0.0 for r in scored]),
        found_all=_mean([1.0 if r.recall == 1.0 else 0.0 for r in scored]),
        mrr=_mean([r.reciprocal_rank or 0.0 for r in scored]),
    )


def skip_reason(question: EvalQuestion) -> str | None:
    if question.ask_as:
        return "needs document permissions"
    if not question.answerable:
        return "needs an agent to answer"
    return None


async def score_questions(
    engine: AsyncEngine, eval_set: EvalSet, *, brain_id: str, k: int
) -> list[QuestionResult]:
    results = []
    async with engine.connect() as conn:
        for q in eval_set.questions:
            reason = skip_reason(q)
            if reason:
                results.append(QuestionResult(q.id, q.type, False, reason))
                continue
            hits = await lexical_search(conn, brain_id=brain_id, query=q.question, limit=CHUNKS_SEARCHED)
            ranked = rank_documents(hits)
            cited = tuple(PurePosixPath(p).name for p in q.must_cite)
            top = tuple(ranked[:k])
            positions = [ranked.index(c) + 1 for c in cited if c in ranked]
            results.append(
                QuestionResult(
                    q.id,
                    q.type,
                    True,
                    cited=cited,
                    found=top,
                    recall=sum(c in top for c in cited) / len(cited),
                    reciprocal_rank=1 / min(positions) if positions else 0.0,
                )
            )
    return results


async def run_eval(
    engine: AsyncEngine,
    blobs: BlobStore,
    worker: Worker,
    eval_set: EvalSet,
    corpus: Mapping[str, Path],
    *,
    pack: str,
    ingest_pack_ref: str,
    k: int = 5,
) -> tuple[IngestSummary, EvalReport]:
    """Ingest the corpus (by file name) and score every question."""
    brain = eval_brain(pack, ingest_pack_ref, eval_set.language)
    files = {PurePosixPath(rel).name: path.read_bytes() for rel, path in corpus.items()}
    summary = await ingest_corpus(engine, blobs, worker, brain, files)
    results = await score_questions(engine, eval_set, brain_id=brain.id, k=k)
    return summary, EvalReport(pack, ingest_pack_ref, k, tuple(results))
