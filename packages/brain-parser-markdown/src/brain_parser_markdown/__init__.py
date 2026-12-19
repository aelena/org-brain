"""Markdown and plain-text parser for Company Brain (section_scheme 1)."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from brain_parser_sdk import ParsedDocument, ParsedSection, ParserSpec, ParseStats, RawItem

__all__ = ["SPEC", "MarkdownParser", "slug"]

SUPPORTED = frozenset({"text/markdown", "text/x-markdown", "text/plain"})
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")


def slug(text: str) -> str:
    """Lowercase ASCII words joined by ``-``; accents dropped."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-") or "section"


class MarkdownParser:
    def __init__(self, *, max_heading_level: int = 3) -> None:
        if not 1 <= max_heading_level <= 6:
            raise ValueError("max_heading_level must be between 1 and 6")
        self.max_heading_level = max_heading_level

    def supports(self, item: RawItem) -> bool:
        return item.mime_type.split(";")[0].strip().lower() in SUPPORTED

    async def parse(self, item: RawItem) -> ParsedDocument:
        text = item.content.decode("utf-8-sig").replace("\r\n", "\n")
        occurred_at = _date(item.metadata)
        if item.mime_type.startswith("text/plain"):
            raw: list[tuple[str, list[str], str]] = [("body", [], text)]
        else:
            raw = self._split(text)
        sections = [
            ParsedSection(section_key=key, heading_path=path, markdown=body, occurred_at=occurred_at)
            for key, path, body in raw
            if body.strip()
        ]
        return ParsedDocument(
            sections=sections, stats=ParseStats(chars=sum(len(s.markdown) for s in sections))
        )

    def _split(self, text: str) -> list[tuple[str, list[str], str]]:
        path: list[tuple[int, str]] = []
        current: list[str] = []
        out: list[tuple[list[str], str]] = []
        fence: str | None = None

        def flush() -> None:
            out.append(([title for _, title in path], "\n".join(current).strip("\n") + "\n"))

        for line in text.split("\n"):
            fence_match = _FENCE.match(line)
            if fence_match:
                marker = fence_match.group(1)
                if fence is None:
                    fence = marker[0] * 3
                elif marker.startswith(fence):
                    fence = None
            heading = None if fence else _HEADING.match(line)
            if heading and len(heading.group(1)) <= self.max_heading_level:
                flush()
                level, title = len(heading.group(1)), heading.group(2).strip()
                path = [(lvl, t) for lvl, t in path if lvl < level] + [(level, title)]
                current = [line]
            else:
                current.append(line)
        flush()

        keys: dict[str, int] = {}
        result = []
        for titles, body in out:
            base = "/".join(slug(t) for t in titles) if titles else "_preamble"
            keys[base] = keys.get(base, 0) + 1
            key = base if keys[base] == 1 else f"{base}-{keys[base]}"
            result.append((key, titles, body))
        return result


def _date(metadata: dict[str, Any]) -> str | None:
    for field in ("modified_at", "created_at"):
        value = metadata.get(field)
        if isinstance(value, str) and value:
            return value
    return None


def _make(*, max_heading_level: int = 3) -> MarkdownParser:
    return MarkdownParser(max_heading_level=max_heading_level)


SPEC = ParserSpec(name="markdown", section_scheme=1, needs=(), factory=_make)
