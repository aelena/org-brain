from __future__ import annotations

from typing import Any

import pytest
from brain_parser_sdk import RawItem
from pydantic import ValidationError

from company_brain.packs.check import check_pack
from company_brain.packs.loader import PackRepository
from company_brain.packs.ontology import Ontology
from company_brain.packs.structural import (
    StructuralRules,
    apply_structural,
    validate_structural,
)
from company_brain.packs.taxonomy import Taxonomy

TAX = "https://example.org/brain/sales/tax#"


@pytest.fixture(scope="module")
def sales(repo: PackRepository) -> tuple[StructuralRules, Ontology, Taxonomy]:
    resolved = repo.resolve("sales")
    report = check_pack(resolved)
    assert report.ontology is not None and report.taxonomy is not None
    return resolved.structural, report.ontology, report.taxonomy


def _item(source_type: str, **metadata: Any) -> RawItem:
    return RawItem(
        source_type=source_type,
        mime_type="application/json",
        name="item.json",
        content=b"",
        metadata=metadata,
    )


def test_crm_record_writes_its_facts(sales: tuple[StructuralRules, Ontology, Taxonomy]) -> None:
    rules, onto, tax = sales
    item = _item(
        "crm_record",
        name="ACME - Mantenimiento 2027",
        account="ACME",
        stage="Negotiation",
        owner="Lucía Martín",
        products=["Preventivo", "Monitorización"],
        stage_changed_at="2026-11-12",
    )
    result = apply_structural(rules, item, onto, tax)
    by_relation = {(f.relation, f.object.name) for f in result.facts}
    assert by_relation == {
        ("de_cuenta", "ACME"),
        ("en_etapa", "Negociación"),
        ("propiedad_de", "Lucía Martín"),
        ("interesada_en", "Mantenimiento preventivo"),
        ("interesada_en", "Monitorización"),
    }
    stage = next(f for f in result.facts if f.relation == "en_etapa")
    assert stage.object.concept_iri == TAX + "negociacion"
    assert stage.valid_from == "2026-11-12"
    assert all(f.origin == "structural" for f in result.facts)
    assert result.skipped == []


def test_missing_fields_and_unknown_concepts_are_skipped_not_guessed(
    sales: tuple[StructuralRules, Ontology, Taxonomy],
) -> None:
    rules, onto, tax = sales
    item = _item("crm_record", name="Opp", stage="Limbo", products=["Drones"])
    result = apply_structural(rules, item, onto, tax)
    assert result.facts == []
    text = "\n".join(result.skipped)
    for expected in ("{account}", "'Limbo'", "{owner}", "'Drones'", "valid_from"):
        assert expected in text
    # Without a subject the rule writes nothing.
    assert apply_structural(rules, _item("crm_record"), onto, tax).skipped == [
        "crm_record: subject needs {name}"
    ]


def test_reverse_each_and_when(sales: tuple[StructuralRules, Ontology, Taxonomy]) -> None:
    rules, onto, tax = sales
    invite = _item(
        "outlook",
        is_meeting_invite=True,
        subject="Seguimiento ACME",
        sent_date="2026-11-12",
        attendees=[{"name": "Ana Ruiz"}, {"name": "Luis Pardo"}, {"email": "x@example.org"}],
    )
    result = apply_structural(rules, invite, onto, tax)
    assert [(f.subject.name, f.relation, f.object.name) for f in result.facts] == [
        ("Ana Ruiz", "participa_en", "Seguimiento ACME 2026-11-12"),
        ("Luis Pardo", "participa_en", "Seguimiento ACME 2026-11-12"),
    ]
    assert len(result.skipped) == 1
    plain = _item("outlook", is_meeting_invite=False, subject="Hola", sent_date="2026-11-12")
    assert apply_structural(rules, plain, onto, tax).facts == []


def test_item_fields_and_attributes(sales: tuple[StructuralRules, Ontology, Taxonomy]) -> None:
    rules, onto, tax = sales
    doc = RawItem(
        source_type="sharepoint",
        mime_type="application/pdf",
        name="Plan 2027.pdf",
        content=b"",
        metadata={"created_by_name": "Ana Ruiz"},
    )
    [fact] = apply_structural(rules, doc, onto, tax).facts
    assert (fact.subject.type, fact.subject.name, fact.object.name) == (
        "Documento",
        "Plan 2027.pdf",
        "Ana Ruiz",
    )

    quote = _item(
        "crm_quote", reference="OF-2026-118", opportunity_name="ACME", amount="48000", currency="EUR"
    )
    result = apply_structural(rules, quote, onto, tax)
    assert result.facts[0].subject.name == "Oferta OF-2026-118"
    assert result.attributes[0].values == {"importe": "48000", "moneda": "EUR"}
    bad = apply_structural(
        rules, _item("crm_quote", reference="1", opportunity_name="A", currency="JPY"), onto, tax
    )
    assert bad.attributes == []
    assert any("'JPY' is not one of" in s for s in bad.skipped)


def _rules(rule: dict[str, Any]) -> StructuralRules:
    return StructuralRules.model_validate({"rules": [rule]})


def test_validation_against_the_ontology(sales: tuple[StructuralRules, Ontology, Taxonomy]) -> None:
    _, onto, _ = sales
    base = {"source_type": "x", "subject": {"type": "Oportunidad", "name": "{n}"}}
    cases = {
        "no class 'Nave'": {**base, "subject": {"type": "Nave", "name": "{n}"}},
        "Entidad is abstract": {**base, "subject": {"type": "Entidad", "name": "{n}"}},
        "no relation 'vende'": {
            **base,
            "facts": [{"relation": "vende", "object": {"type": "Cuenta", "name": "{a}"}}],
        },
        "Persona is not a Cuenta": {
            **base,
            "facts": [{"relation": "de_cuenta", "object": {"type": "Persona", "name": "{a}"}}],
        },
        "Cuenta is not a Oportunidad": {
            **base,
            "subject": {"type": "Cuenta", "name": "{n}"},
            "facts": [{"relation": "de_cuenta", "object": {"type": "Cuenta", "name": "{a}"}}],
        },
        "concept_from needs a class with skos_scheme": {
            **base,
            "facts": [{"relation": "de_cuenta", "object": {"type": "Cuenta", "concept_from": "{a}"}}],
        },
        "has no attribute 'precio'": {**base, "attributes": {"precio": "{p}"}},
        "only item.name": {**base, "subject": {"type": "Oportunidad", "name": "{item.size}"}},
        "unbalanced braces": {**base, "valid_from": "{date"},
        "is not a field path": {**base, "subject": {"type": "Oportunidad", "name": "{a b}"}},
    }
    for expected, rule in cases.items():
        problems = validate_structural(_rules(rule), onto)
        assert any(expected in p for p in problems), (expected, problems)
    reverse_ok = {
        "source_type": "x",
        "subject": {"type": "Evento", "name": "{e}"},
        "facts": [
            {"relation": "participa_en", "reverse": True, "object": {"type": "Persona", "name": "{p}"}}
        ],
    }
    assert validate_structural(_rules(reverse_ok), onto) == []


def test_rule_shape_errors() -> None:
    with pytest.raises(ValidationError, match="exactly one of name or concept_from"):
        _rules({"source_type": "x", "subject": {"type": "A", "name": "{a}", "concept_from": "{b}"}})
    with pytest.raises(ValidationError, match="each and as go together"):
        _rules(
            {
                "source_type": "x",
                "subject": {"type": "A", "name": "{a}"},
                "facts": [{"relation": "r", "each": "xs", "object": {"type": "B", "name": "{x}"}}],
            }
        )
    with pytest.raises(ValidationError, match="cannot be empty"):
        _rules({"source_type": "x", "subject": {"type": "A", "name": " "}})
    with pytest.raises(ValidationError, match="Extra inputs"):
        _rules({"source_type": "x", "subject": {"type": "A", "name": "{a}"}, "valid_to": "{b}"})
