from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from company_brain.errors import ConfigError
from company_brain.packs.check import check_pack
from company_brain.packs.loader import PackRepository
from company_brain.packs.model import DomainPack
from company_brain.packs.ontology import load_ontology
from company_brain.packs.taxonomy import label_key, load_taxonomies

TAX = "https://example.org/brain/sales/tax#"


def _edit(path: Path, **changes: object) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    data.update(changes)
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


# ------------------------------------------------------------------ model


def test_unknown_fields_and_bad_values_are_rejected() -> None:
    with pytest.raises(ValidationError, match="Extra inputs"):
        DomainPack.model_validate({"name": "x", "version": "1.0.0", "cardinality": {}})
    with pytest.raises(ValidationError, match="semver"):
        DomainPack(name="x", version="1.0")
    with pytest.raises(ValidationError, match="name@major"):
        DomainPack(name="x", version="1.0.0", imports=["core"])
    with pytest.raises(ValidationError, match="invalid version range"):
        DomainPack(name="x", version="1.0.0", requires_parsers={"docling": "about 1"})


def test_duplicate_parser_rules_are_rejected() -> None:
    rule = {"match": {"mime_type": "text/plain"}, "use": "markdown"}
    with pytest.raises(ValidationError, match="duplicate parser rule"):
        DomainPack.model_validate({"name": "x", "version": "1.0.0", "parsers": [rule, rule]})


# ------------------------------------------------------------------ loading and inheritance


def test_example_packs_pass_every_static_check(repo: PackRepository) -> None:
    for name in repo.names():
        report = check_pack(repo.resolve(name))
        assert report.ok, report.problems


def test_sales_inherits_from_core(repo: PackRepository) -> None:
    sales = repo.resolve("sales@0")
    assert [p.name for p in sales.chain] == ["core", "sales"]
    assert set(sales.requires_parsers) == {"docling", "azure_doc_intel", "transcript", "crm_record"}
    # Own rules first, inherited after.
    assert sales.parsers[0].match == {"source_type": "teams_transcript"}
    assert {"mime_type": "application/pdf"} in [r.match for r in sales.parsers]
    # Retrieval merges field by field: sales sets recency_bias, core sets lexical_weight.
    assert sales.retrieval.recency_bias == 0.6
    assert sales.retrieval.rerank_min_facts == 4
    # Instructions and structural rules accumulate, core first.
    core_text = (Path(sales.sources["core"]) / "extraction.md").read_text(encoding="utf-8").strip()
    assert sales.extraction_prompt.startswith(core_text)
    assert len(sales.extraction_prompt) > len(core_text)
    assert [r.source_type for r in sales.structural.rules] == [
        "sharepoint",
        "outlook",
        "crm_record",
        "crm_quote",
    ]


def test_version_references(repo: PackRepository) -> None:
    assert repo.resolve("sales@0.3.0").ref == "sales@0.3.0"
    with pytest.raises(ConfigError, match="different major"):
        repo.resolve("sales@1")
    with pytest.raises(ConfigError, match="not found"):
        repo.resolve("insurance")


def test_import_of_a_missing_major_fails(packs_copy: Path) -> None:
    _edit(packs_copy / "sales" / "pack.yaml", imports=["core@2"])
    with pytest.raises(ConfigError, match="sales imports core@2"):
        PackRepository(packs_copy).resolve("sales")


def test_import_cycle_fails(packs_copy: Path) -> None:
    _edit(packs_copy / "core" / "pack.yaml", imports=["sales@0"])
    with pytest.raises(ConfigError, match="cycle"):
        PackRepository(packs_copy).resolve("sales")


def test_overriding_rule_replaces_the_inherited_one(packs_copy: Path) -> None:
    rule = {"match": {"mime_type": "application/pdf"}, "use": "docling", "options": {"ocr": True}}
    _edit(packs_copy / "sales" / "pack.yaml", parsers=[rule])
    sales = PackRepository(packs_copy).resolve("sales")
    pdf = [r for r in sales.parsers if r.match == {"mime_type": "application/pdf"}]
    assert len(pdf) == 1 and pdf[0].options == {"ocr": True} and pdf[0].fallback is None


def test_parser_ranges_intersect(packs_copy: Path) -> None:
    _edit(packs_copy / "sales" / "pack.yaml", requires_parsers={"docling": ">=1.4"})
    sales = PackRepository(packs_copy).resolve("sales")
    assert sales.requires_parsers["docling"] == ">=1.2,<2,>=1.4"


# ------------------------------------------------------------------ static checks that fail


def test_check_reports_every_problem_at_once(packs_copy: Path) -> None:
    _edit(
        packs_copy / "sales" / "pack.yaml",
        relations={"no_such_relation": {"recency_half_life_days": 3}},
        parsers=[{"match": {"source_type": "x"}, "use": "ghost"}],
        taxonomies=["taxonomies/stages.ttl"],
    )
    (packs_copy / "sales" / "eval" / "probe.yaml").unlink()
    problems = check_pack(PackRepository(packs_copy).resolve("sales")).problems
    text = "\n".join(problems)
    assert "'ghost' is not in requires_parsers" in text
    assert "'no_such_relation' is not a relation" in text
    assert "tax#productos is not in the pack's taxonomies" in text
    assert "eval/probe.yaml is missing" in text


def test_relation_without_cardinality_is_a_problem(packs_copy: Path) -> None:
    path = packs_copy / "core" / "ontology.yaml"
    text = path.read_text(encoding="utf-8").replace("      cardinality: single\n", "", 1)
    path.write_text(text, encoding="utf-8")
    problems = check_pack(PackRepository(packs_copy).resolve("core")).problems
    assert any("declares no valid cardinality" in p for p in problems)


# ------------------------------------------------------------------ ontology and taxonomy


def test_ontology_model(repo: PackRepository) -> None:
    onto = load_ontology(repo.resolve("sales").ontology_path)
    assert onto.relations["en_etapa"].cardinality == "single"
    assert onto.relations["participa_en"].cardinality == "append"
    assert onto.is_a("Cuenta", "Organizacion") and not onto.is_a("Persona", "Organizacion")
    assert onto.classes["Etapa"].skos_scheme == TAX + "etapas"
    assert onto.classes["Oferta"].attributes["moneda"].enum_values == {"EUR", "USD", "GBP"}
    assert onto.classes["Entidad"].abstract


def test_missing_ontology_is_a_config_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_ontology(tmp_path / "nope.yaml")


def test_taxonomy_labels_hierarchy_and_languages(repo: PackRepository) -> None:
    tax = load_taxonomies(repo.resolve("sales").taxonomy_paths)
    assert tax.resolve(TAX + "etapas", "NEGOCIACION").iri == TAX + "negociacion"  # type: ignore[union-attr]
    assert tax.resolve(TAX + "etapas", "Negotiation").iri == TAX + "negociacion"  # type: ignore[union-attr]
    assert tax.resolve(TAX + "productos", "O&M").iri == TAX + "mantenimiento"  # type: ignore[union-attr]
    assert tax.resolve(TAX + "etapas", "Mantenimiento") is None
    assert tax.resolve("https://nowhere#x", "a") is None
    assert tax.descendants(TAX + "mantenimiento") == [
        TAX + "mantenimiento",
        TAX + "mantenimiento_correctivo",
        TAX + "mantenimiento_preventivo",
    ]
    assert label_key("  Negociación, final! ") == "negociacion final"
