"""Structural facts: what a source knows for certain, written by code, not by a model.

A pack's ``structural.yaml`` holds rules like::

    rules:
      - source_type: crm_record
        when: {is_won: false}                     # optional: equality on metadata
        subject: {type: Oportunidad, name: "{name}"}
        facts:
          - relation: en_etapa
            object: {type: Etapa, concept_from: "{stage}"}
          - relation: interesada_en
            each: products                        # one fact per element of the list
            as: product                           # name of the element in templates
            object: {type: Producto, concept_from: "{product}"}
        attributes: {importe: "{amount}"}
        valid_from: "{stage_changed_at}"

Templates (``{field}``, ``{a.b}``) read ``RawItem.metadata``; ``{item.name}``,
``{item.source_type}`` and ``{item.mime_type}`` read the item itself. A rule
whose subject cannot be rendered writes nothing; a fact or attribute whose
fields are missing is skipped and reported, never guessed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from brain_parser_sdk import RawItem
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from company_brain.errors import ConfigError
from company_brain.packs.ontology import Ontology
from company_brain.packs.taxonomy import Taxonomy

_FIELD = re.compile(r"\{([^{}]*)\}")
_PATH = re.compile(r"^[A-Za-z_][\w]*(\.[A-Za-z_][\w]*)*$")
_RESERVED = frozenset({"item"})


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class NodeRef(_Strict):
    """A node named by a template, or bound to a taxonomy concept."""

    type: str
    name: str | None = None
    concept_from: str | None = None
    """Template whose value is resolved against the scheme of ``type`` (label or synonym)."""

    @model_validator(mode="after")
    def _one_naming(self) -> NodeRef:
        if (self.name is None) == (self.concept_from is None):
            raise ValueError("a node needs exactly one of name or concept_from")
        if not self.template.strip():
            raise ValueError("a node name cannot be empty")
        return self

    @property
    def template(self) -> str:
        return self.name if self.name is not None else self.concept_from or ""


class FactRule(_Strict):
    relation: str
    object: NodeRef
    reverse: bool = False
    """The object is the subject of the relation (``Persona participa_en Evento``)."""
    each: str | None = None
    """Metadata path of a list: one fact per element."""
    as_: str | None = Field(default=None, alias="as")

    @model_validator(mode="after")
    def _each_needs_as(self) -> FactRule:
        if (self.each is None) != (self.as_ is None):
            raise ValueError("each and as go together")
        if self.as_ is not None and (not self.as_.isidentifier() or self.as_ in _RESERVED):
            raise ValueError(f"as must be an identifier other than {sorted(_RESERVED)}, got {self.as_!r}")
        return self


class StructuralRule(_Strict):
    source_type: str
    when: dict[str, Any] = Field(default_factory=dict)
    subject: NodeRef
    facts: list[FactRule] = Field(default_factory=list)
    attributes: dict[str, str] = Field(default_factory=dict)
    valid_from: str | None = None


class StructuralRules(_Strict):
    rules: list[StructuralRule] = Field(default_factory=list)


def load_structural(path: Path) -> StructuralRules:
    if not path.is_file():
        return StructuralRules()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return StructuralRules.model_validate(data)
    except (yaml.YAMLError, ValidationError) as exc:
        raise ConfigError(f"invalid structural rules in {path}: {exc}") from exc


def _template_fields(template: str) -> list[str]:
    return _FIELD.findall(template)


def validate_structural(rules: StructuralRules, ontology: Ontology) -> list[str]:
    """Problems of the rules against the ontology; empty means they compile."""
    problems: list[str] = []
    for i, rule in enumerate(rules.rules):
        where = f"structural rule {i + 1} ({rule.source_type})"
        problems += _check_node(where + " subject", rule.subject, ontology)
        subject_cls = ontology.classes.get(rule.subject.type)
        for template in [*rule.attributes.values(), rule.valid_from or ""]:
            problems += _check_template(where, template)
        for attr in rule.attributes:
            if subject_cls is not None and attr not in subject_cls.attributes:
                problems.append(f"{where}: {rule.subject.type} has no attribute {attr!r}")
        for fact in rule.facts:
            fwhere = f"{where}, fact {fact.relation}"
            problems += _check_node(fwhere + " object", fact.object, ontology)
            if fact.each is not None and not _PATH.match(fact.each):
                problems.append(f"{fwhere}: each must be a metadata path, got {fact.each!r}")
            relation = ontology.relations.get(fact.relation)
            if relation is None:
                problems.append(f"{fwhere}: the ontology has no relation {fact.relation!r}")
                continue
            source, target = rule.subject.type, fact.object.type
            if fact.reverse:
                source, target = target, source
            if source in ontology.classes and not ontology.is_a(source, relation.domain):
                problems.append(f"{fwhere}: {source} is not a {relation.domain} (domain of {relation.name})")
            if target in ontology.classes and not ontology.is_a(target, relation.range):
                problems.append(f"{fwhere}: {target} is not a {relation.range} (range of {relation.name})")
    return problems


def _check_node(where: str, node: NodeRef, ontology: Ontology) -> list[str]:
    cls = ontology.classes.get(node.type)
    if cls is None:
        return [f"{where}: the ontology has no class {node.type!r}"]
    problems = []
    if cls.abstract:
        problems.append(f"{where}: {node.type} is abstract")
    if node.concept_from is not None and cls.skos_scheme is None:
        problems.append(f"{where}: concept_from needs a class with skos_scheme; {node.type} has none")
    return problems + _check_template(where, node.template)


def _check_template(where: str, template: str) -> list[str]:
    if template.count("{") != template.count("}"):
        return [f"{where}: unbalanced braces in {template!r}"]
    problems = []
    for path in _template_fields(template):
        if not _PATH.match(path):
            problems.append(f"{where}: {{{path}}} is not a field path")
        elif path.split(".")[0] == "item" and path not in {"item.name", "item.source_type", "item.mime_type"}:
            problems.append(f"{where}: {{{path}}}: only item.name, item.source_type and item.mime_type exist")
    return problems


# ---------------------------------------------------------------- applying


@dataclass(frozen=True)
class NodeValue:
    type: str
    name: str
    concept_iri: str | None = None


@dataclass(frozen=True)
class StructuralFact:
    subject: NodeValue
    relation: str
    object: NodeValue
    valid_from: str | None
    origin: str = "structural"


@dataclass(frozen=True)
class NodeAttributes:
    node: NodeValue
    values: dict[str, str]


@dataclass
class StructuralResult:
    facts: list[StructuralFact] = field(default_factory=list)
    attributes: list[NodeAttributes] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


class _Missing(Exception):
    pass


def _lookup(context: Mapping[str, Any], path: str) -> Any:
    value: Any = context
    for part in path.split("."):
        if not isinstance(value, Mapping) or part not in value or value[part] in (None, ""):
            raise _Missing("{" + path + "}")
        value = value[part]
    return value


def _render(template: str, context: Mapping[str, Any]) -> str:
    fields = _template_fields(template)
    if len(fields) == 1 and template == "{" + fields[0] + "}":
        return str(_lookup(context, fields[0]))
    return _FIELD.sub(lambda m: str(_lookup(context, m.group(1))), template)


def apply_structural(
    rules: StructuralRules, item: RawItem, ontology: Ontology, taxonomy: Taxonomy
) -> StructuralResult:
    """Facts and attributes the rules write for ``item``. Pure: writes nothing."""
    result = StructuralResult()
    context: dict[str, Any] = {
        **item.metadata,
        "item": {"name": item.name, "source_type": item.source_type, "mime_type": item.mime_type},
    }
    for rule in rules.rules:
        if rule.source_type != item.source_type:
            continue
        if any(item.metadata.get(k) != v for k, v in rule.when.items()):
            continue
        try:
            subject = _node(rule.subject, context, ontology, taxonomy)
        except _Missing as exc:
            result.skipped.append(f"{rule.source_type}: subject needs {exc}")
            continue
        valid_from = None
        if rule.valid_from:
            try:
                valid_from = _render(rule.valid_from, context)
            except _Missing as exc:
                result.skipped.append(f"{rule.source_type}: valid_from needs {exc}; using the item date")
        for fact in rule.facts:
            result.facts += _facts(fact, subject, context, valid_from, ontology, taxonomy, result.skipped)
        values = _attributes(rule, subject, context, ontology, result.skipped)
        if values:
            result.attributes.append(NodeAttributes(subject, values))
    return result


def _node(ref: NodeRef, context: Mapping[str, Any], ontology: Ontology, taxonomy: Taxonomy) -> NodeValue:
    text = _render(ref.template, context)
    if ref.concept_from is None:
        return NodeValue(ref.type, text)
    scheme = ontology.classes[ref.type].skos_scheme or ""
    concept = taxonomy.resolve(scheme, text)
    if concept is None:
        raise _Missing(f"a concept of {scheme} called {text!r}")
    return NodeValue(ref.type, concept.label(), concept.iri)


def _facts(
    fact: FactRule,
    subject: NodeValue,
    context: dict[str, Any],
    valid_from: str | None,
    ontology: Ontology,
    taxonomy: Taxonomy,
    skipped: list[str],
) -> Iterable[StructuralFact]:
    contexts: list[dict[str, Any]] = [context]
    if fact.each is not None and fact.as_ is not None:
        try:
            elements = _lookup(context, fact.each)
        except _Missing:
            skipped.append(f"{fact.relation}: no {fact.each} in the metadata")
            return []
        if not isinstance(elements, list):
            elements = [elements]
        contexts = [{**context, fact.as_: element} for element in elements]
    out = []
    for ctx in contexts:
        try:
            other = _node(fact.object, ctx, ontology, taxonomy)
        except _Missing as exc:
            skipped.append(f"{fact.relation}: needs {exc}")
            continue
        source, target = (other, subject) if fact.reverse else (subject, other)
        out.append(StructuralFact(source, fact.relation, target, valid_from))
    return out


def _attributes(
    rule: StructuralRule,
    subject: NodeValue,
    context: Mapping[str, Any],
    ontology: Ontology,
    skipped: list[str],
) -> dict[str, str]:
    cls = ontology.classes[subject.type]
    values = {}
    for name, template in rule.attributes.items():
        try:
            value = _render(template, context)
        except _Missing as exc:
            skipped.append(f"attribute {name}: needs {exc}")
            continue
        allowed = cls.attributes[name].enum_values
        if allowed is not None and value not in allowed:
            skipped.append(f"attribute {name}: {value!r} is not one of {sorted(allowed)}")
            continue
        values[name] = value
    return values
