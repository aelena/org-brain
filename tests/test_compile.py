from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from brain_parser_docling import pdf_available
from brain_parser_sdk import ParsedDocument, ParsedSection, ParserSpec, ParseStats, RawItem

from company_brain.cli import main
from company_brain.deps import Deps
from company_brain.errors import ConfigError, NoParserError
from company_brain.packs.cache import PackCache
from company_brain.packs.compile import compile_pack, parse_with_fallback
from company_brain.packs.loader import PackRepository
from company_brain.parsers.registry import InstalledParser, discover_parsers, load_allowed


class FakeParser:
    def __init__(
        self, *, text: str = "texto", fail: bool = False, pages: int | None = None, mime: str = ""
    ) -> None:
        self.text, self.fail, self.pages, self.mime = text, fail, pages, mime
        self.calls = 0

    def supports(self, item: RawItem) -> bool:
        return not self.mime or item.mime_type == self.mime

    async def parse(self, item: RawItem) -> ParsedDocument:
        self.calls += 1
        if self.fail:
            raise RuntimeError("boom")
        section = ParsedSection(section_key="s", markdown=self.text)
        return ParsedDocument(sections=[section], stats=ParseStats(chars=len(self.text), pages=self.pages))


def _any_options(**_: Any) -> FakeParser:
    return FakeParser()


def _installed(
    name: str, version: str = "1.3.0", factory: Any = _any_options, needs: tuple[str, ...] = ()
) -> InstalledParser:
    spec = ParserSpec(name=name, section_scheme=1, needs=needs, factory=factory)
    return InstalledParser(spec=spec, distribution=f"brain-parser-{name}", version=version)


INSTALLED = {
    "docling": _installed("docling", "1.3.0"),
    "azure_doc_intel": _installed("azure_doc_intel", "1.0.2"),
    "transcript": _installed("transcript", "1.0.0"),
    "crm_record": _installed("crm_record", "1.1.0"),
}


def _pdf(**metadata: Any) -> RawItem:
    return RawItem(
        source_type="sharepoint", mime_type="application/pdf", name="a.pdf", content=b"", metadata=metadata
    )


# ------------------------------------------------------------------ registry


def _ep(name: str, dist: str, value: Any, version: str = "1.0.0") -> SimpleNamespace:
    loaded: list[str] = []

    def load() -> Any:
        loaded.append(name)
        return value

    return SimpleNamespace(
        name=name, dist=SimpleNamespace(name=dist, version=version), load=load, loaded=loaded
    )


def test_registry_checks_the_allowlist_before_loading() -> None:
    good = _ep("markdown", "brain-parser-markdown", INSTALLED["docling"].spec)
    evil = _ep("evil", "brain-parser-evil", None)
    found = discover_parsers({"Brain_Parser_Markdown"}, eps=lambda: [good, evil])  # type: ignore[arg-type,return-value]
    assert list(found) == ["docling"]
    assert found["docling"].distribution == "brain-parser-markdown"
    assert evil.loaded == []  # never imported


def test_registry_rejects_wrong_contract_duplicates_and_non_specs() -> None:
    spec = INSTALLED["docling"].spec
    old = spec.model_copy(update={"contract": 0})
    cases = {
        "contract 0": [_ep("a", "d1", old)],
        "provided twice": [_ep("a", "d1", spec), _ep("b", "d2", spec)],
        "is not a ParserSpec": [_ep("a", "d1", object())],
    }
    for message, eps in cases.items():
        with pytest.raises(ConfigError, match=message):
            discover_parsers({"d1", "d2"}, eps=lambda eps=eps: eps)  # type: ignore[misc]


def test_real_entry_point_is_discovered() -> None:
    found = discover_parsers({"brain-parser-markdown"})
    assert found["markdown"].version == "1.0.0"
    assert discover_parsers(set()) == {}


def test_allowlist_file(tmp_path: Path) -> None:
    path = tmp_path / "allowed.yaml"
    path.write_text("distributions: [Brain_Parser_Docling]\n", encoding="utf-8")
    assert load_allowed(path) == {"brain-parser-docling"}
    path.write_text("distribution: []\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="invalid parser allowlist"):
        load_allowed(path)
    with pytest.raises(ConfigError, match="not found"):
        load_allowed(tmp_path / "missing.yaml")


# ------------------------------------------------------------------ compiling


def test_sales_compiles_with_its_parsers(repo: PackRepository) -> None:
    compiled = compile_pack(repo.resolve("sales"), INSTALLED, Deps())
    assert compiled.ref == "sales@0.3.0"
    assert compiled.retrieval.recency_bias == 0.6
    crm = RawItem(source_type="crm_record", mime_type="application/json", name="x", content=b"")
    assert compiled.parsers.select(crm).main.info.spec.name == "crm_record"
    rule = compiled.parsers.select(_pdf())
    assert (rule.main.label, rule.fallback and rule.fallback.label) == (
        "docling@1.3.0",
        "azure_doc_intel@1.0.2",
    )
    with pytest.raises(NoParserError):
        compiled.parsers.select(RawItem(source_type="x", mime_type="image/png", name="p.png", content=b""))


def test_missing_and_out_of_range_parsers_break_compilation(repo: PackRepository) -> None:
    installed = {**INSTALLED, "docling": _installed("docling", "2.0.0")}
    del installed["crm_record"]
    with pytest.raises(ConfigError) as err:
        compile_pack(repo.resolve("sales"), installed, Deps())
    text = "\n".join(err.value.problems)
    assert "docling >=1.0,<2; installed: 2.0.0" in text
    assert "crm_record >=1.0,<2; none is installed" in text


def test_options_a_factory_does_not_accept_break_compilation(packs_copy: Path) -> None:
    pack = packs_copy / "sales" / "pack.yaml"
    data = yaml.safe_load(pack.read_text(encoding="utf-8"))
    data["parsers"][0]["options"] = {"speakers": True}
    pack.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")

    def strict(*, max_gap_s: int = 60, speaker_labels: bool = False) -> FakeParser:
        return FakeParser()

    installed = {**INSTALLED, "transcript": _installed("transcript", "1.0.0", factory=strict)}
    with pytest.raises(ConfigError, match="not accepted"):
        compile_pack(PackRepository(packs_copy).resolve("sales"), installed, Deps())


def test_needs_are_injected_and_checked(repo: PackRepository) -> None:
    received: dict[str, Any] = {}

    def factory(*, ocr: bool = False, blob: Any = None, model: str = "") -> FakeParser:
        received.update(ocr=ocr, blob=blob)
        return FakeParser()

    installed = {**INSTALLED, "docling": _installed("docling", factory=factory, needs=("blob",))}
    with pytest.raises(ConfigError, match="collaborators not available"):
        compile_pack(repo.resolve("sales"), installed, Deps())
    store = object()
    compile_pack(repo.resolve("sales"), installed, Deps(blob=store))
    assert received == {"ocr": False, "blob": store}


def test_static_problems_also_stop_compilation(packs_copy: Path) -> None:
    (packs_copy / "sales" / "eval" / "questions.yaml").unlink()
    with pytest.raises(ConfigError, match=r"questions\.yaml is missing"):
        compile_pack(PackRepository(packs_copy).resolve("sales"), INSTALLED, Deps())


# ------------------------------------------------------------------ fallback


async def _run(repo: PackRepository, main: FakeParser, fallback: FakeParser, item: RawItem) -> Any:
    installed = {
        **INSTALLED,
        "docling": _installed("docling", factory=lambda **_: main),
        "azure_doc_intel": _installed("azure_doc_intel", "1.0.2", factory=lambda **_: fallback),
    }
    compiled = compile_pack(repo.resolve("sales"), installed, Deps())
    return await parse_with_fallback(compiled.parsers.select(item), item)


async def test_fallback_by_error_emptiness_and_thinness(repo: PackRepository) -> None:
    ok = await _run(repo, FakeParser(text="x" * 500, pages=1), FakeParser(text="ocr"), _pdf())
    assert (ok.parser.spec.name, ok.fallback_reason) == ("docling", None)

    for main_parser, reason in [
        (FakeParser(fail=True), "error"),
        (FakeParser(text="  "), "empty"),
        (FakeParser(text="x" * 100, pages=2), "thin"),  # 50 chars per page < 200
    ]:
        out = await _run(repo, main_parser, FakeParser(text="ocr"), _pdf())
        assert (out.parser.spec.name, out.fallback_reason, out.document.sections[0].markdown) == (
            "azure_doc_intel",
            reason,
            "ocr",
        )


async def test_without_fallback_errors_propagate(repo: PackRepository) -> None:
    installed = {**INSTALLED, "docling": _installed("docling", factory=lambda **_: FakeParser(fail=True))}
    compiled = compile_pack(repo.resolve("sales"), installed, Deps())
    docx = RawItem(
        source_type="sharepoint",
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        name="a.docx",
        content=b"",
    )
    with pytest.raises(RuntimeError, match="boom"):
        await parse_with_fallback(compiled.parsers.select(docx), docx)


# ------------------------------------------------------------------ cache and end to end


async def test_cache_compiles_once_per_ref(repo: PackRepository) -> None:
    calls: list[str] = []

    def loader(ref: str) -> Any:
        calls.append(ref)
        return repo.resolve(ref)

    cache = PackCache(loader, INSTALLED, Deps())
    first, second = await asyncio.gather(cache.get("sales@0"), cache.get("sales@0"))
    assert first is second and calls == ["sales@0"]


async def test_end_to_end_with_the_real_markdown_parser(packs_copy: Path) -> None:
    notes = packs_copy / "memos"
    (notes / "eval").mkdir(parents=True)
    (notes / "eval" / "questions.yaml").write_text("questions: []\n", encoding="utf-8")
    (notes / "eval" / "probe.yaml").write_text("questions: []\n", encoding="utf-8")
    (notes / "ontology.yaml").write_text(
        (packs_copy / "sales" / "ontology.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    (notes / "extraction.md").write_text("Notas internas.\n", encoding="utf-8")
    (notes / "pack.yaml").write_text(
        yaml.safe_dump(
            {
                "name": "memos",
                "version": "0.1.0",
                "imports": ["core@1"],
                "requires_parsers": {"markdown": ">=1,<2"},
                "taxonomies": [
                    f"../sales/taxonomies/{t}" for t in ("stages.ttl", "products.ttl", "sectors.ttl")
                ],
                "parsers": [{"match": {"mime_type": "text/markdown"}, "use": "markdown"}],
            }
        ),
        encoding="utf-8",
    )
    installed = {
        **discover_parsers({"brain-parser-markdown"}),
        **{k: INSTALLED[k] for k in ("docling", "azure_doc_intel")},
    }
    compiled = compile_pack(PackRepository(packs_copy).resolve("memos"), installed, Deps())
    item = RawItem(
        source_type="upload",
        mime_type="text/markdown",
        name="n.md",
        content=b"# Uno\n\nhola\n\n# Dos\n\nadios\n",
    )
    out = await parse_with_fallback(compiled.parsers.select(item), item)
    assert [s.section_key for s in out.document.sections] == ["uno", "dos"]
    assert out.parser.distribution == "brain-parser-markdown" and out.section_scheme == 1


REAL_PARSERS = {"brain-parser-markdown", "brain-parser-docling"}
PROPUESTA = Path(__file__).resolve().parents[1] / "packages/brain-parser-docling/tests/golden/propuesta.docx"


@pytest.mark.skipif(not pdf_available(), reason="core sends PDFs to docling: needs its pdf extra")
async def test_end_to_end_with_the_real_docling_parser(repo: PackRepository) -> None:
    installed = {**discover_parsers(REAL_PARSERS), "azure_doc_intel": INSTALLED["azure_doc_intel"]}
    compiled = compile_pack(repo.resolve("core"), installed, Deps())
    item = RawItem(
        source_type="sharepoint",
        mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        name="propuesta.docx",
        content=PROPUESTA.read_bytes(),
    )
    out = await parse_with_fallback(compiled.parsers.select(item), item)
    assert out.parser.distribution == "brain-parser-docling" and out.fallback_reason is None
    assert out.document.sections[1].section_key == "propuesta-de-mantenimiento-acme/alcance"


def test_the_notes_pack_compiles_without_the_pdf_extra(
    repo: PackRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    import brain_parser_docling

    monkeypatch.setattr(brain_parser_docling, "pdf_available", lambda: False)
    compile_pack(repo.resolve("notes"), discover_parsers(REAL_PARSERS), Deps())


@pytest.mark.skipif(pdf_available(), reason="checks the build error without the pdf extra")
def test_real_docling_without_its_pdf_extra_does_not_compile_core(repo: PackRepository) -> None:
    installed = {**discover_parsers(REAL_PARSERS), "azure_doc_intel": INSTALLED["azure_doc_intel"]}
    with pytest.raises(ConfigError) as err:
        compile_pack(repo.resolve("core"), installed, Deps())
    assert any("brain-parser-docling[pdf]" in p for p in err.value.problems)


# ------------------------------------------------------------------ CLI


def test_cli(capsys: pytest.CaptureFixture[str], packs_copy: Path) -> None:
    assert main(["packs", "check", str(packs_copy)]) == 0
    assert "3 of 3 packs pass" in capsys.readouterr().out
    (packs_copy / "sales" / "eval" / "probe.yaml").unlink()
    assert main(["packs", "check", str(packs_copy), "--pack", "sales"]) == 1
    assert "probe.yaml is missing" in capsys.readouterr().out
    assert main(["packs", "check", str(packs_copy), "--pack", "nope"]) == 1
    assert main(["parsers", "schema"]) == 0
    assert '"contract": 1' in capsys.readouterr().out
    allowed = Path(__file__).resolve().parent.parent / "config" / "parsers" / "allowed.yaml"
    assert main(["parsers", "list", "--allowed", str(allowed)]) == 0
    assert "markdown" in capsys.readouterr().out
    assert main(["packs", "compile", "sales", "--root", str(packs_copy), "--allowed", str(allowed)]) == 1
