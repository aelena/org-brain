from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from brain_parser_sdk import (
    CONTRACT,
    ParsedDocument,
    ParsedSection,
    ParserSpec,
    ParseStats,
    RawItem,
    contract_schemas,
)
from brain_parser_sdk.testing import (
    Release,
    assert_golden,
    check_document,
    check_parser,
    check_release,
    check_version_bump,
    release_from_goldens,
    render_golden,
)
from pydantic import ValidationError


def _doc(*keys: str, text: str = "abc") -> ParsedDocument:
    sections = [ParsedSection(section_key=k, heading_path=[k], markdown=text) for k in keys]
    return ParsedDocument(sections=sections, stats=ParseStats(chars=len(text) * len(keys)))


class _Echo:
    def __init__(self, *, prefix: str = "") -> None:
        self.prefix = prefix

    def supports(self, item: RawItem) -> bool:
        return item.mime_type == "text/plain"

    async def parse(self, item: RawItem) -> ParsedDocument:
        text = self.prefix + item.content.decode()
        return ParsedDocument(
            sections=[ParsedSection(section_key="body", markdown=text)], stats=ParseStats(chars=len(text))
        )


def _item(mime: str = "text/plain") -> RawItem:
    return RawItem(source_type="upload", mime_type=mime, name="a.txt", content=b"hello")


def test_section_key_must_be_clean() -> None:
    with pytest.raises(ValidationError):
        ParsedSection(section_key=" padded", markdown="")
    with pytest.raises(ValidationError):
        ParsedSection(section_key="", markdown="")


def test_parser_spec_name_is_an_identifier() -> None:
    with pytest.raises(ValidationError):
        ParserSpec(name="Bad-Name", section_scheme=1, factory=_Echo)
    spec = ParserSpec(name="echo", section_scheme=1, factory=_Echo)
    assert spec.contract == CONTRACT


def test_check_document_finds_duplicates_and_bad_stats() -> None:
    assert check_document(_doc("a", "b")) == []
    doc = ParsedDocument(
        sections=[ParsedSection(section_key="a", markdown="x"), ParsedSection(section_key="a", markdown="y")],
        stats=ParseStats(chars=5),
    )
    problems = check_document(doc)
    assert any("duplicate" in p for p in problems)
    assert any("stats.chars" in p for p in problems)


async def test_check_parser_accepts_a_good_parser() -> None:
    spec = ParserSpec(name="echo", section_scheme=1, factory=_Echo)
    assert await check_parser(spec, [_item()], [_item("application/pdf")], options={"prefix": "> "}) == []


async def test_check_parser_reports_supports_mismatch_and_missing_needs() -> None:
    spec = ParserSpec(name="echo", section_scheme=1, factory=_Echo)
    problems = await check_parser(spec, [_item("application/pdf")], [_item()])
    assert len(problems) == 2

    def needy(**kwargs: Any) -> _Echo:
        return _Echo()

    spec = ParserSpec(name="echo", section_scheme=1, needs=("blob",), factory=needy)
    assert "collaborators" in (await check_parser(spec, [_item()]))[0]
    assert await check_parser(spec, [_item()], needs={"blob": object()}) == []


def test_golden_roundtrip(tmp_path: Path) -> None:
    doc = _doc("intro", "usage")
    assert_golden(doc, tmp_path, "sample", update=True)
    assert_golden(doc, tmp_path, "sample", update=False)
    with pytest.raises(AssertionError, match="section_key changed"):
        assert_golden(_doc("intro", "use"), tmp_path, "sample", update=False)
    with pytest.raises(AssertionError, match="Markdown differs"):
        assert_golden(_doc("intro", "usage", text="xyz"), tmp_path, "sample", update=False)


def _release(version: str, scheme: int, keys: list[str], md: str = "m") -> Release:
    return Release(version=version, section_scheme=scheme, section_keys={"g": keys}, markdown={"g": md})


@pytest.mark.parametrize(
    ("current", "ok"),
    [
        (_release("1.0.1", 1, ["a"]), True),  # patch, nothing changed
        (_release("1.0.1", 1, ["a"], md="n"), False),  # Markdown changed in a patch
        (_release("1.1.0", 1, ["a"], md="n"), True),  # Markdown changed in a minor
        (_release("1.1.0", 1, ["b"]), False),  # keys changed in a minor
        (_release("2.0.0", 1, ["b"]), False),  # keys changed, scheme kept
        (_release("2.0.0", 2, ["b"]), True),  # keys changed, major + scheme
        (_release("1.1.0", 2, ["a"]), False),  # scheme changed without major
        (_release("1.0.0", 1, ["a"]), False),  # same version
    ],
)
def test_version_bump_rules(current: Release, ok: bool) -> None:
    problems = check_version_bump(_release("1.0.0", 1, ["a"]), current)
    assert (problems == []) is ok, problems


def test_release_snapshots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("RECORD_RELEASE", raising=False)
    goldens, releases = tmp_path / "golden", tmp_path / "releases"
    goldens.mkdir()
    assert check_release(goldens, releases, "1.0.0", 1) == [f"no golden files in {goldens}"]
    assert_golden(_doc("intro"), goldens, "g", update=True)
    assert "no release snapshot" in check_release(goldens, releases, "1.0.0", 1)[0]
    assert check_release(goldens, releases, "1.0.0", 1, record=True) == []
    assert release_from_goldens(goldens, "1.0.0", 1).section_keys == {"g": ["intro"]}
    assert check_release(goldens, releases, "1.0.0", 1) == []  # unchanged, same version

    assert_golden(_doc("intro", text="new"), goldens, "g", update=True)
    assert "output differs from the released 1.0.0" in check_release(goldens, releases, "1.0.0", 1)[0]
    assert check_release(goldens, releases, "1.0.1", 1) == [
        "Markdown changed: that requires at least a minor version"
    ]
    assert check_release(goldens, releases, "1.1.0", 1, record=True) == []
    assert sorted(p.name for p in releases.iterdir()) == ["1.0.0.json", "1.1.0.json"]

    assert_golden(_doc("usage", text="new"), goldens, "g", update=True)
    assert check_release(goldens, releases, "1.2.0", 1, record=True) == [
        "section keys changed: that requires a major version",
        "section keys changed: section_scheme must go up",
    ]
    assert not (releases / "1.2.0.json").exists()  # a failing check records nothing
    assert check_release(goldens, releases, "2.0.0", 2) == []


def test_render_and_schemas() -> None:
    assert "<!-- section: a | a -->" in render_golden(_doc("a"))
    schemas = contract_schemas()
    assert schemas["contract"] == CONTRACT
    assert "content" in schemas["RawItem"]["properties"]
