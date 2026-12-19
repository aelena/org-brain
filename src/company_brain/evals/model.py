"""The general evaluation set of a pack: ``eval/questions.yaml`` and its corpus.

Every question says what a good answer is and which documents of the corpus it
must cite (paths relative to the corpus directory). A question whose answer is
not in the corpus, or that the asker may not see, expects ``NO_SABE``.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Literal, get_args

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from company_brain.config.model import FTS_CONFIGS
from company_brain.errors import ConfigError

NO_ANSWER = "NO_SABE"
"""The expected answer when the right answer is "I don't know"."""

QuestionType = Literal[
    "factual",
    "relacional",
    "temporal",
    "agregada",
    "negativa",
    "permisos",
    "trampa_temporal",
    "cambios",
    "idioma_cruzado",
]
QUESTION_TYPES: tuple[str, ...] = get_args(QuestionType)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _relative_paths(value: tuple[str, ...]) -> tuple[str, ...]:
    for path in value:
        pure = PurePosixPath(path)
        if pure.is_absolute() or ".." in pure.parts or "\\" in path:
            raise ValueError(f"cited documents are paths inside the corpus, with /: {path!r}")
    return value


class EvalQuestion(_Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")
    type: QuestionType
    question: str = Field(min_length=1)
    expected: str = Field(min_length=1)
    must_cite: tuple[str, ...] = ()
    must_not_cite: tuple[str, ...] = ()
    ask_as: str | None = None
    """The role that asks, for questions about permissions."""
    notes: str = ""

    _paths = field_validator("must_cite", "must_not_cite")(_relative_paths)

    @property
    def answerable(self) -> bool:
        return self.expected != NO_ANSWER

    @model_validator(mode="after")
    def _consistent(self) -> EvalQuestion:
        if self.answerable and not self.must_cite:
            raise ValueError(f"{self.id}: an answer comes from documents; list them in must_cite")
        if not self.answerable and self.must_cite:
            raise ValueError(f"{self.id}: expects {NO_ANSWER}, so it cannot cite anything")
        if self.type == "negativa" and self.answerable:
            raise ValueError(f"{self.id}: a negative question expects {NO_ANSWER}")
        if self.type == "permisos" and not self.ask_as:
            raise ValueError(f"{self.id}: a permissions question says who asks (ask_as)")
        both = set(self.must_cite) & set(self.must_not_cite)
        if both:
            raise ValueError(f"{self.id}: both cited and forbidden: {sorted(both)}")
        return self


class EvalSet(_Strict):
    corpus: str = "corpus"
    """Directory of the corpus, relative to the questions file."""
    corpus_date: date | None = None
    """"Today" for questions without a date."""
    language: str = "simple"
    """Text search configuration of the brain the corpus is ingested into."""
    questions: tuple[EvalQuestion, ...] = Field(min_length=1)

    @field_validator("language")
    @classmethod
    def _language(cls, value: str) -> str:
        if value not in FTS_CONFIGS:
            raise ValueError(f"unknown text search configuration {value!r}")
        return value

    @field_validator("questions")
    @classmethod
    def _unique_ids(cls, value: tuple[EvalQuestion, ...]) -> tuple[EvalQuestion, ...]:
        repeated = sorted(k for k, n in Counter(q.id for q in value).items() if n > 1)
        if repeated:
            raise ValueError(f"question ids repeat: {repeated}")
        return value

    def counts(self) -> dict[str, int]:
        found = Counter[str](q.type for q in self.questions)
        return {t: found[t] for t in QUESTION_TYPES if found[t]}


def load_eval_set(path: Path) -> EvalSet:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return EvalSet.model_validate(data)
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    except (yaml.YAMLError, ValidationError) as exc:
        raise ConfigError(f"invalid {path}: {exc}") from exc


def corpus_files(corpus_dir: Path) -> dict[str, Path]:
    """Every file of the corpus by its path relative to the corpus directory, with /."""
    return {
        p.relative_to(corpus_dir).as_posix(): p
        for p in sorted(corpus_dir.rglob("*"))
        if p.is_file() and not p.name.startswith(".")
    }


def check_eval_set(eval_set: EvalSet, corpus_dir: Path) -> list[str]:
    """Problems between the questions and the corpus; empty when they agree."""
    if not corpus_dir.is_dir():
        return [f"corpus directory {corpus_dir} does not exist"]
    files = corpus_files(corpus_dir)
    problems: list[str] = []
    # An upload is identified by its file name within the source, so two files
    # with the same name in different folders would be one document.
    names = Counter(PurePosixPath(p).name for p in files)
    problems += [f"file name {n!r} repeats in the corpus" for n, c in sorted(names.items()) if c > 1]
    for q in eval_set.questions:
        for path in (*q.must_cite, *q.must_not_cite):
            if path not in files:
                problems.append(f"{q.id}: {path} is not in the corpus")
    return problems
