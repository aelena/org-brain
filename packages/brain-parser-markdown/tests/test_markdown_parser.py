from __future__ import annotations

from importlib.metadata import version
from pathlib import Path

import pytest
from brain_parser_markdown import SPEC, MarkdownParser, slug
from brain_parser_sdk import RawItem
from brain_parser_sdk.testing import assert_golden, check_parser, check_release

GOLDEN = Path(__file__).parent / "golden"
RELEASES = Path(__file__).parents[1] / "releases"


def _item(path: Path, mime: str = "text/markdown") -> RawItem:
    return RawItem(
        source_type="upload",
        mime_type=mime,
        name=path.name,
        content=path.read_bytes(),
        metadata={"modified_at": "2026-12-01"},
    )


async def test_contract() -> None:
    pdf = RawItem(source_type="upload", mime_type="application/pdf", name="x.pdf", content=b"%PDF")
    assert await check_parser(SPEC, [_item(GOLDEN / "onboarding.md")], [pdf]) == []


@pytest.mark.parametrize("name", sorted(p.stem for p in GOLDEN.glob("*.md") if ".expected" not in p.name))
async def test_golden(name: str) -> None:
    doc = await MarkdownParser().parse(_item(GOLDEN / f"{name}.md"))
    assert_golden(doc, GOLDEN, name)


async def test_keys_paths_and_dates() -> None:
    doc = await MarkdownParser().parse(_item(GOLDEN / "onboarding.md"))
    keys = [s.section_key for s in doc.sections]
    assert keys == [
        "_preamble",
        "onboarding-comercial",
        "onboarding-comercial/herramientas",
        "onboarding-comercial/herramientas/acceso-al-crm",
        "onboarding-comercial/etapas-del-embudo",
        "onboarding-comercial/herramientas-2",
    ]
    crm = doc.sections[3]
    assert crm.heading_path == ["Onboarding comercial", "Herramientas", "Acceso al CRM"]
    assert "# Configuración" in crm.markdown  # inside a code fence
    assert "#### Detalle" in crm.markdown  # below max_heading_level
    assert all(s.occurred_at == "2026-12-01" for s in doc.sections)


async def test_plain_text_is_one_section_and_level_option() -> None:
    item = RawItem(
        source_type="upload", mime_type="text/plain; charset=utf-8", name="a.txt", content=b"# not a heading"
    )
    doc = await MarkdownParser().parse(item)
    assert [s.section_key for s in doc.sections] == ["body"]
    flat = await MarkdownParser(max_heading_level=1).parse(_item(GOLDEN / "onboarding.md"))
    assert [s.section_key for s in flat.sections] == ["_preamble", "onboarding-comercial"]
    with pytest.raises(ValueError):
        MarkdownParser(max_heading_level=7)


def test_slug() -> None:
    assert slug("Etapas del Embudo: 2027!") == "etapas-del-embudo-2027"
    assert slug("Negociación") == "negociacion"
    assert slug("···") == "section"


def test_version_against_last_release() -> None:
    """Goldens and version keep the semver meaning against the last released snapshot."""
    assert check_release(GOLDEN, RELEASES, version("brain-parser-markdown"), SPEC.section_scheme) == []
