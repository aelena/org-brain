"""Office documents and PDF parser for Company Brain, built on Docling (section_scheme 1).

DOCX, PPTX and HTML are read without any model. PDF goes through Docling's
layout model and needs the ``pdf`` extra (``brain-parser-docling[pdf]``), which
brings torch; a parser built with ``pdf=True`` without it fails at build time,
so a pack that sends PDFs here does not compile instead of failing per file.
"""

from __future__ import annotations

import asyncio
import importlib.util
import re
import threading
import unicodedata
from io import BytesIO
from typing import TYPE_CHECKING, Any

from brain_parser_sdk import ParsedDocument, ParsedSection, ParserSpec, ParseStats, RawItem

if TYPE_CHECKING:
    from docling.document_converter import DocumentConverter

__all__ = ["SPEC", "DoclingParser", "pdf_available", "slug", "split_markdown"]

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PPTX = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
PDF = "application/pdf"
HTML = "text/html"
XHTML = "application/xhtml+xml"

_EXTENSION = {DOCX: ".docx", PPTX: ".pptx", PDF: ".pdf", HTML: ".html", XHTML: ".html"}
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^[ \t]{0,3}(`{3,}|~{3,})")
_ESCAPE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!|<>&])")


def pdf_available() -> bool:
    """Whether the layout model's dependencies (the ``pdf`` extra) are installed."""
    return all(importlib.util.find_spec(m) is not None for m in ("torch", "docling_ibm_models"))


def slug(text: str) -> str:
    """Lowercase ASCII words joined by ``-``; accents dropped."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_text.lower()).strip("-") or "section"


def split_markdown(text: str, max_heading_level: int) -> list[tuple[str, list[str], str]]:
    """Split Markdown into ``(section_key, heading_path, body)`` by ATX headings.

    The key is the slugged heading path joined with ``/``, with ``-2``, ``-3``...
    for repeated paths and ``_preamble`` for text before the first heading.
    Headings inside fenced code and deeper than ``max_heading_level`` do not split.
    """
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
        if heading and len(heading.group(1)) <= max_heading_level:
            flush()
            level, title = len(heading.group(1)), _ESCAPE.sub(r"\1", heading.group(2).strip())
            path = [(lvl, t) for lvl, t in path if lvl < level] + [(level, title)]
            current = [line]
        else:
            current.append(line)
    flush()

    counts: dict[str, int] = {}
    result = []
    for titles, body in out:
        if not body.strip():
            continue
        base = "/".join(slug(t) for t in titles) if titles else "_preamble"
        counts[base] = counts.get(base, 0) + 1
        key = base if counts[base] == 1 else f"{base}-{counts[base]}"
        result.append((key, titles, body))
    return result


class DoclingParser:
    """DOCX, PPTX, HTML and (with the ``pdf`` extra) PDF into one section per heading.

    Docling exports the whole document to Markdown (title ``#``, then one ``#``
    more per heading level; in a deck, each slide title is ``#``), and the
    Markdown is split by heading as in ``brain-parser-markdown``. Images are
    dropped; tables stay as Markdown tables.
    """

    def __init__(
        self,
        *,
        pdf: bool = True,
        ocr: bool = False,
        tables: bool = True,
        max_heading_level: int = 3,
        timeout_seconds: float | None = 300,
        artifacts_path: str | None = None,
    ) -> None:
        if not 1 <= max_heading_level <= 6:
            raise ValueError("max_heading_level must be between 1 and 6")
        if ocr:
            raise ValueError("ocr: true is not supported yet; use a fallback parser for scanned PDFs")
        if pdf and not pdf_available():
            raise ValueError(
                "PDF needs Docling's layout model: install brain-parser-docling[pdf], or set pdf: false"
            )
        if timeout_seconds is not None and timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        self.pdf = pdf
        self.tables = tables
        self.max_heading_level = max_heading_level
        self.timeout_seconds = timeout_seconds
        self.artifacts_path = artifacts_path
        self._converter: DocumentConverter | None = None
        self._lock = threading.Lock()

    def supports(self, item: RawItem) -> bool:
        mime = _mime(item)
        return mime in _EXTENSION and (mime != PDF or self.pdf)

    async def parse(self, item: RawItem) -> ParsedDocument:
        if not self.supports(item):
            raise ValueError(f"{item.name}: {item.mime_type} is not supported by this parser")
        markdown, pages = await asyncio.to_thread(self._convert, item)
        occurred_at = _date(item.metadata)
        sections = [
            ParsedSection(section_key=key, heading_path=path, markdown=body, occurred_at=occurred_at)
            for key, path, body in split_markdown(markdown, self.max_heading_level)
        ]
        return ParsedDocument(
            sections=sections,
            stats=ParseStats(pages=pages or None, chars=sum(len(s.markdown) for s in sections)),
        )

    def _convert(self, item: RawItem) -> tuple[str, int]:
        from docling.datamodel.base_models import ConversionStatus, DocumentStream

        name = item.name
        extension = _EXTENSION[_mime(item)]
        if not name.lower().endswith(extension):
            name += extension
        with self._lock:
            converter = self._converter = self._converter or self._build()
            result = converter.convert(DocumentStream(name=name, stream=BytesIO(item.content)))
        if result.status != ConversionStatus.SUCCESS:
            errors = "; ".join(e.error_message for e in result.errors) or result.status.value
            raise RuntimeError(f"{item.name}: Docling conversion {result.status.value}: {errors}")
        doc = result.document
        markdown = doc.export_to_markdown(escape_underscores=False, image_placeholder="")
        pages: int = doc.num_pages()  # type: ignore[no-untyped-call]
        return markdown.replace("\r\n", "\n"), pages

    def _build(self) -> DocumentConverter:
        from docling.datamodel.base_models import InputFormat
        from docling.document_converter import DocumentConverter, FormatOption

        formats = [InputFormat.DOCX, InputFormat.PPTX, InputFormat.HTML]
        options: dict[InputFormat, FormatOption] = {}
        if self.pdf:
            from docling.datamodel.pipeline_options import PdfPipelineOptions
            from docling.document_converter import PdfFormatOption

            formats.append(InputFormat.PDF)
            pipeline = PdfPipelineOptions(
                do_ocr=False,
                do_table_structure=self.tables,
                generate_page_images=False,
                generate_picture_images=False,
                document_timeout=self.timeout_seconds,
                artifacts_path=self.artifacts_path,
            )
            options[InputFormat.PDF] = PdfFormatOption(pipeline_options=pipeline)
        return DocumentConverter(allowed_formats=formats, format_options=options)


def _mime(item: RawItem) -> str:
    return item.mime_type.split(";")[0].strip().lower()


def _date(metadata: dict[str, Any]) -> str | None:
    for field in ("modified_at", "created_at"):
        value = metadata.get(field)
        if isinstance(value, str) and value:
            return value
    return None


def _make(
    *,
    pdf: bool = True,
    ocr: bool = False,
    tables: bool = True,
    max_heading_level: int = 3,
    timeout_seconds: float | None = 300,
    artifacts_path: str | None = None,
) -> DoclingParser:
    return DoclingParser(
        pdf=pdf,
        ocr=ocr,
        tables=tables,
        max_heading_level=max_heading_level,
        timeout_seconds=timeout_seconds,
        artifacts_path=artifacts_path,
    )


SPEC = ParserSpec(name="docling", section_scheme=1, needs=(), factory=_make)
