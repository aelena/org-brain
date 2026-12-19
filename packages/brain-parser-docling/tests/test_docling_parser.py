from __future__ import annotations

from importlib.metadata import version
from pathlib import Path

import pytest
from brain_parser_docling import (
    DOCX,
    HTML,
    PDF,
    PPTX,
    SPEC,
    DoclingParser,
    pdf_available,
    slug,
    split_markdown,
)
from brain_parser_sdk import RawItem
from brain_parser_sdk.testing import assert_golden, check_parser, check_release

GOLDEN = Path(__file__).parent / "golden"
RELEASES = Path(__file__).parents[1] / "releases"
MIME = {".docx": DOCX, ".pptx": PPTX, ".html": HTML, ".pdf": PDF}
OFFICE = ["guia.html", "propuesta.docx", "revision.pptx"]

needs_pdf = pytest.mark.skipif(not pdf_available(), reason="needs brain-parser-docling[pdf]")


def _item(name: str, *, mime: str | None = None, rename: str | None = None) -> RawItem:
    path = GOLDEN / name
    return RawItem(
        source_type="upload",
        mime_type=mime or MIME[path.suffix],
        name=rename or name,
        content=path.read_bytes(),
        metadata={"modified_at": "2026-12-01"},
    )


@pytest.fixture(scope="module")
def office() -> DoclingParser:
    return DoclingParser(pdf=False)


async def test_contract() -> None:
    markdown = RawItem(source_type="upload", mime_type="text/markdown", name="a.md", content=b"# a")
    pdf = RawItem(source_type="upload", mime_type=PDF, name="x.pdf", content=b"%PDF")
    problems = await check_parser(SPEC, [_item(n) for n in OFFICE], [markdown, pdf], options={"pdf": False})
    assert problems == []


@pytest.mark.parametrize("name", OFFICE)
async def test_golden(office: DoclingParser, name: str) -> None:
    assert_golden(await office.parse(_item(name)), GOLDEN, Path(name).stem)


@needs_pdf
async def test_golden_pdf() -> None:
    assert_golden(await DoclingParser().parse(_item("informe.pdf")), GOLDEN, "informe")


async def test_docx_sections(office: DoclingParser) -> None:
    doc = await office.parse(_item("propuesta.docx"))
    assert [s.section_key for s in doc.sections] == [
        "propuesta-de-mantenimiento-acme",
        "propuesta-de-mantenimiento-acme/alcance",
        "propuesta-de-mantenimiento-acme/alcance/plantas-incluidas",
        "propuesta-de-mantenimiento-acme/condiciones",
        "propuesta-de-mantenimiento-acme/alcance-2",
    ]
    plants = doc.sections[2]
    assert plants.heading_path == ["Propuesta de mantenimiento ACME", "Alcance", "Plantas incluidas"]
    assert "| Norte" in plants.markdown  # the table stays a Markdown table
    assert "Detalle por inversor" in plants.markdown  # below max_heading_level
    assert "cláusula_7" in doc.sections[3].markdown  # underscores are not escaped
    assert all(s.occurred_at == "2026-12-01" for s in doc.sections)
    assert doc.stats.pages is None  # a DOCX has no pages


async def test_pptx_and_html(office: DoclingParser) -> None:
    deck = await office.parse(_item("revision.pptx"))
    assert [s.section_key for s in deck.sections] == ["revision-trimestral", "embudo", "proximos-pasos"]
    assert deck.stats.pages == 3
    page = await office.parse(_item("guia.html", mime="text/html; charset=utf-8", rename="guia"))
    assert [s.section_key for s in page.sections] == [
        "guia-de-soporte",
        "guia-de-soporte/prioridades",
        "guia-de-soporte/contacto",
    ]
    assert "never in the output" not in "".join(s.markdown for s in page.sections)


async def test_options_and_errors(office: DoclingParser) -> None:
    flat = await DoclingParser(pdf=False, max_heading_level=1).parse(_item("propuesta.docx"))
    assert [s.section_key for s in flat.sections] == ["propuesta-de-mantenimiento-acme"]
    for kwargs in ({"max_heading_level": 7}, {"ocr": True}, {"timeout_seconds": 0}):
        with pytest.raises(ValueError):
            DoclingParser(pdf=False, **kwargs)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="not supported"):
        await office.parse(_item("informe.pdf"))
    with pytest.raises(Exception, match="broken"):
        await office.parse(RawItem(source_type="upload", mime_type=DOCX, name="broken", content=b"no zip"))


@pytest.mark.skipif(pdf_available(), reason="checks the message without the pdf extra")
def test_pdf_without_extra_fails_at_build() -> None:
    with pytest.raises(ValueError, match=r"brain-parser-docling\[pdf\]"):
        SPEC.factory()


def test_split_markdown() -> None:
    text = "intro\n\n# A\n\n```\n# not a heading\n```\n\n## B\\_c\n\nx\n\n# A\n\ny\n\n# Empty\n"
    assert [(k, p) for k, p, _ in split_markdown(text, 3)] == [
        ("_preamble", []),
        ("a", ["A"]),
        ("a/b-c", ["A", "B_c"]),
        ("a-2", ["A"]),
        ("empty", ["Empty"]),
    ]
    assert slug("Próximos pasos!") == "proximos-pasos"
    assert slug("···") == "section"


def test_version_against_last_release() -> None:
    """Goldens and version keep the semver meaning against the last released snapshot."""
    problems = check_release(GOLDEN, RELEASES, version("brain-parser-docling"), SPEC.section_scheme)
    assert problems == []
