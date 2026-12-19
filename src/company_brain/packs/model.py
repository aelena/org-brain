"""The ``pack.yaml`` model (docs/architecture.md, Domain packs). Unknown fields are errors."""

from __future__ import annotations

import re
from typing import Any

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

_SEMVER = re.compile(r"^\d+\.\d+\.\d+(?:[-+.].*)?$")
_IMPORT = re.compile(r"^[a-z][a-z0-9_-]*@\d+$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FallbackWhen(_Strict):
    on_error: bool = True
    """The main parser raises."""
    empty: bool = True
    """The main parser produces no section with text."""
    min_chars_per_page: int | None = Field(default=None, ge=1)
    """For example 200: a scanned PDF without OCR."""


class ParserRule(_Strict):
    match: dict[str, str] = Field(min_length=1)
    """Fields of ``RawItem`` (or of its metadata) that must be equal, e.g. ``{source_type: crm_record}``."""
    use: str
    options: dict[str, Any] = Field(default_factory=dict)
    fallback: str | None = None
    fallback_options: dict[str, Any] = Field(default_factory=dict)
    fallback_when: FallbackWhen = Field(default_factory=FallbackWhen)

    def key(self) -> tuple[tuple[str, str], ...]:
        return tuple(sorted(self.match.items()))


class RelationTuning(_Strict):
    recency_half_life_days: int | None = Field(default=None, ge=1)


class RetrievalProfile(_Strict):
    lexical_weight: float = Field(1.0, ge=0)
    vector_weight: float = Field(1.0, ge=0)
    graph_hops: int = Field(1, ge=0, le=3)
    taxonomy_expansion: bool = True
    recency_bias: float = Field(0.0, ge=0, le=1)
    rerank_min_facts: int = Field(3, ge=0)
    rerank_min_chunks: int = Field(5, ge=0)


class EvalSpec(_Strict):
    questions: str = "eval/questions.yaml"
    probe: str = "eval/probe.yaml"
    extraction: str = "eval/extraction"
    max_regression: dict[str, float] = Field(default_factory=dict)
    floors: dict[str, float] = Field(default_factory=dict)


class DomainPack(_Strict):
    name: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    version: str
    imports: list[str] = Field(default_factory=list)
    requires_parsers: dict[str, str] = Field(default_factory=dict)
    ontology: str = "ontology.yaml"
    taxonomies: list[str] = Field(default_factory=list)
    extraction_prompt: str = "extraction.md"
    structural: str = "structural.yaml"
    parsers: list[ParserRule] = Field(default_factory=list)
    relations: dict[str, RelationTuning] = Field(default_factory=dict)
    retrieval: RetrievalProfile = Field(default_factory=RetrievalProfile)
    eval: EvalSpec = Field(default_factory=EvalSpec)

    @field_validator("version")
    @classmethod
    def _semver(cls, value: str) -> str:
        if not _SEMVER.match(value):
            raise ValueError(f"version must be semver (X.Y.Z), got {value!r}")
        return value

    @field_validator("imports")
    @classmethod
    def _imports(cls, value: list[str]) -> list[str]:
        for ref in value:
            if not _IMPORT.match(ref):
                raise ValueError(f"an import is name@major, e.g. core@1; got {ref!r}")
        return value

    @field_validator("requires_parsers")
    @classmethod
    def _ranges(cls, value: dict[str, str]) -> dict[str, str]:
        for name, spec in value.items():
            try:
                SpecifierSet(spec)
            except InvalidSpecifier as exc:
                raise ValueError(f"requires_parsers.{name}: invalid version range {spec!r}") from exc
        return value

    @model_validator(mode="after")
    def _unique_rules(self) -> DomainPack:
        seen: set[tuple[tuple[str, str], ...]] = set()
        for rule in self.parsers:
            if rule.key() in seen:
                raise ValueError(f"duplicate parser rule for match {dict(rule.key())}")
            seen.add(rule.key())
        return self

    @property
    def major(self) -> int:
        return int(self.version.split(".")[0])

    @property
    def ref(self) -> str:
        return f"{self.name}@{self.version}"
