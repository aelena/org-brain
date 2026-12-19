"""Contract between the Company Brain core and its parsers (spec §6.2).

The major version of this distribution is the contract version: a parser built
against ``brain-parser-sdk 1.x`` works with any core that speaks contract 1.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, field_validator

__all__ = [
    "CONTRACT",
    "ENTRY_POINT_GROUP",
    "ParseStats",
    "ParsedDocument",
    "ParsedSection",
    "Parser",
    "ParserSpec",
    "RawItem",
    "contract_schemas",
]

CONTRACT = 1
"""Version of the contract this SDK defines."""

ENTRY_POINT_GROUP = "company_brain.parsers"
"""Entry point group where parser distributions publish their ``ParserSpec``."""

TimeSource = Literal["explicit", "document_date", "inferred"]


class RawItem(BaseModel):
    """One element downloaded by a connector, before parsing."""

    model_config = ConfigDict(frozen=True)

    source_type: str = Field(description='Kind of source: "sharepoint", "teams_transcript", "crm_record"...')
    mime_type: str
    name: str
    content: bytes
    metadata: dict[str, Any] = Field(
        default_factory=dict, description="Author, dates, attendees... filled by the connector."
    )


class ParsedSection(BaseModel):
    """One section of a parsed document; it becomes one episode."""

    model_config = ConfigDict(frozen=True)

    section_key: str = Field(description="Stable within a section_scheme; unique within a document.")
    heading_path: list[str] = Field(default_factory=list)
    markdown: str
    occurred_at: str | None = Field(default=None, description="ISO 8601 date or datetime.")
    time_source: TimeSource = "document_date"
    structural_facts: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("section_key")
    @classmethod
    def _key_is_clean(cls, value: str) -> str:
        if not value or value != value.strip():
            raise ValueError("section_key must be non-empty and have no surrounding whitespace")
        return value


class ParseStats(BaseModel):
    model_config = ConfigDict(frozen=True)

    pages: int | None = Field(default=None, ge=0)
    chars: int = Field(ge=0)


class ParsedDocument(BaseModel):
    model_config = ConfigDict(frozen=True)

    sections: list[ParsedSection]
    stats: ParseStats


@runtime_checkable
class Parser(Protocol):
    """What a parser factory returns."""

    def supports(self, item: RawItem) -> bool: ...

    async def parse(self, item: RawItem) -> ParsedDocument: ...


class ParserSpec(BaseModel):
    """What every parser distribution exports through its entry point.

    The parser's version is not written here: it is the version of its
    distribution, which the core reads from the installed package metadata.
    """

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$", description="Name domain packs use to reference it.")
    contract: int = CONTRACT
    section_scheme: int = Field(ge=1, description="Raised whenever the way section_key is computed changes.")
    needs: tuple[str, ...] = Field(default=(), description='Collaborators it asks for: "http", "blob"...')
    factory: Callable[..., Parser] = Field(description="Receives the pack's options plus its needs.")


def contract_schemas() -> dict[str, Any]:
    """JSON Schema of the contract's input and output, for out-of-process parsers (spec §6.6)."""
    return {
        "contract": CONTRACT,
        "RawItem": RawItem.model_json_schema(),
        "ParsedDocument": ParsedDocument.model_json_schema(),
    }


def _main() -> None:  # pragma: no cover - convenience for `python -m brain_parser_sdk`
    print(json.dumps(contract_schemas(), indent=2, ensure_ascii=False))
