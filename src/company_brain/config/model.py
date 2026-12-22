"""The brain configuration files (decision D-18).

One file per brain, ``<root>/<brain id>.yaml``, with its sources::

    id: br_sales
    name: Sales
    pack: sales@0.3.0          # exact version: a brain never moves pack by itself
    language: spanish          # Postgres full-text configuration
    sources:
      - id: src_sales_upload
        name: Uploads
        type: upload

Unknown fields are errors. Identifiers are chosen once and never change: the
database keys everything on them.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

__all__ = [
    "FTS_CONFIGS",
    "SOURCE_TYPES",
    "Access",
    "BrainConfig",
    "SourceConfig",
    "SourceFilters",
]

_BRAIN_ID = r"^br_[a-z0-9][a-z0-9_]{1,46}$"
_SOURCE_ID = r"^src_[a-z0-9][a-z0-9_]{1,46}$"
_PRINCIPAL = re.compile(r"^(user|group):[A-Za-z0-9._@-]{1,128}$")
_PINNED_PACK = re.compile(r"^[a-z][a-z0-9_-]*@\d+\.\d+\.\d+$")

FTS_CONFIGS = frozenset(
    {
        "simple", "arabic", "armenian", "basque", "catalan", "danish", "dutch", "english", "finnish",
        "french", "german", "greek", "hindi", "hungarian", "indonesian", "irish", "italian", "lithuanian",
        "nepali", "norwegian", "portuguese", "romanian", "russian", "serbian", "spanish", "swedish",
        "tamil", "turkish", "yiddish",
    }
)  # fmt: skip
"""Text search configurations that ship with PostgreSQL 17."""

SOURCE_TYPES: dict[str, frozenset[str]] = {
    "upload": frozenset(),
    "folder": frozenset({"path", "recursive", "exclude"}),
}
"""Source types with a connector, and the ``target`` keys each one accepts.

A type joins this list with its connector, never before: configuring a source
nothing can read would fail silently every night.
"""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Access(_Strict):
    """Who may use the brain. ``members`` with an empty list is nobody, never everybody."""

    mode: Literal["open", "members"] = "open"
    principals: tuple[str, ...] = ()

    @field_validator("principals")
    @classmethod
    def _principals(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        bad = [p for p in value if not _PRINCIPAL.match(p)]
        if bad:
            raise ValueError(f"principals must look like user:<id> or group:<id>: {bad}")
        if len(set(value)) != len(value):
            raise ValueError("principals repeat")
        return tuple(sorted(value))

    @model_validator(mode="after")
    def _open_has_no_list(self) -> Access:
        if self.mode == "open" and self.principals:
            raise ValueError("an open brain takes no principals; use mode: members")
        return self


class SourceFilters(_Strict):
    extensions: tuple[str, ...] = ()
    """Lowercase, with the dot (``.pdf``). Empty: whatever a parser rule of the pack accepts."""
    max_file_size_mb: float = Field(25, gt=0, le=500)

    @field_validator("extensions")
    @classmethod
    def _extensions(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        bad = [e for e in value if not re.fullmatch(r"\.[a-z0-9]{1,10}", e)]
        if bad:
            raise ValueError(f"extensions are lowercase with a leading dot, like .pdf: {bad}")
        return tuple(sorted(set(value)))


def _check_folder_target(target: dict[str, Any]) -> None:
    path = target.get("path")
    if not isinstance(path, str) or not path.strip():
        raise ValueError("a folder source needs target.path, the directory to read")
    if not isinstance(target.get("recursive", True), bool):
        raise ValueError("target.recursive is true or false")
    exclude = target.get("exclude", [])
    if not isinstance(exclude, list) or not all(isinstance(p, str) and p for p in exclude):
        raise ValueError("target.exclude is a list of glob patterns, like archive/*")


class SourceConfig(_Strict):
    id: str = Field(pattern=_SOURCE_ID)
    name: str = Field(min_length=1, max_length=200)
    type: str
    target: dict[str, Any] = Field(default_factory=dict)
    filters: SourceFilters = Field(default_factory=SourceFilters)
    state: Literal["enabled", "disabled"] = "enabled"

    @model_validator(mode="after")
    def _type_and_target(self) -> SourceConfig:
        if self.type not in SOURCE_TYPES:
            raise ValueError(f"source type {self.type!r} has no connector yet; known: {sorted(SOURCE_TYPES)}")
        unknown = sorted(set(self.target) - SOURCE_TYPES[self.type])
        if unknown:
            raise ValueError(f"target keys {unknown} are not used by {self.type} sources")
        if self.type == "folder":
            _check_folder_target(self.target)
        return self


class BrainConfig(_Strict):
    id: str = Field(pattern=_BRAIN_ID)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field("", max_length=1000)
    pack: str
    language: str = "simple"
    state: Literal["active", "archived"] = "active"
    access: Access = Field(default_factory=Access)
    sources: tuple[SourceConfig, ...] = ()

    @field_validator("pack")
    @classmethod
    def _pinned(cls, value: str) -> str:
        if not _PINNED_PACK.match(value):
            raise ValueError(f"pack must be pinned to an exact version, like sales@0.3.0, not {value!r}")
        return value

    @field_validator("language")
    @classmethod
    def _language(cls, value: str) -> str:
        if value not in FTS_CONFIGS:
            raise ValueError(f"language {value!r} is not a PostgreSQL text search configuration")
        return value

    @field_validator("sources")
    @classmethod
    def _unique_sources(cls, value: tuple[SourceConfig, ...]) -> tuple[SourceConfig, ...]:
        ids = [s.id for s in value]
        repeated = sorted({i for i in ids if ids.count(i) > 1})
        if repeated:
            raise ValueError(f"source ids repeat: {repeated}")
        return value
