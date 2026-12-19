"""A domain pack's LinkML ontology, reduced to what the core needs.

Conventions checked here:

- a slot whose range is a class is a **relation** (a graph edge with temporal
  validity) and declares ``annotations.cardinality``: ``single``, ``multi`` or
  ``append``;
- a slot whose range is a type or an enum is an **attribute** of the node;
- every class and every relation has a description, because the extraction
  model reads them;
- ``annotations.skos_scheme`` on a class says its instances are concepts of
  that taxonomy scheme.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from linkml_runtime.utils.schemaview import SchemaView

from company_brain.errors import ConfigError

Cardinality = Literal["single", "multi", "append"]
_IDENTITY_SLOTS = frozenset({"id", "nombre", "name"})


@dataclass(frozen=True)
class OntologyClass:
    name: str
    description: str
    abstract: bool
    ancestors: frozenset[str]
    """Includes the class itself."""
    skos_scheme: str | None
    """Expanded IRI of the scheme, if the class is bound to a taxonomy."""
    attributes: dict[str, Attribute] = field(default_factory=dict)


@dataclass(frozen=True)
class Attribute:
    name: str
    range: str
    enum_values: frozenset[str] | None = None


@dataclass(frozen=True)
class Relation:
    name: str
    description: str
    domain: str
    range: str
    cardinality: Cardinality


@dataclass(frozen=True)
class Ontology:
    name: str
    version: str | None
    classes: dict[str, OntologyClass]
    relations: dict[str, Relation]
    problems: tuple[str, ...] = ()
    """Convention violations; a pack with problems does not compile."""

    def is_a(self, child: str, parent: str) -> bool:
        cls = self.classes.get(child)
        return cls is not None and parent in cls.ancestors


def load_ontology(path: Path) -> Ontology:
    """Load a LinkML schema, its imports included, and check the conventions."""
    if not path.is_file():
        raise ConfigError(f"ontology not found: {path}")
    try:
        view = SchemaView(str(path))
        all_classes = view.all_classes()
    except Exception as exc:  # LinkML raises many unrelated types for a broken schema
        raise ConfigError(f"cannot read ontology {path}: {exc}") from exc

    problems: list[str] = []
    enums = {name: frozenset(e.permissible_values or {}) for name, e in view.all_enums().items()}
    class_names = set(all_classes)

    classes: dict[str, OntologyClass] = {}
    relations: dict[str, Relation] = {}
    for name, cls in all_classes.items():
        if not cls.description:
            problems.append(f"class {name} has no description")
        scheme_ann = cls.annotations.get("skos_scheme") if cls.annotations else None
        scheme = view.expand_curie(scheme_ann.value) if scheme_ann else None
        attributes: dict[str, Attribute] = {}
        for slot in view.class_induced_slots(name):
            if slot.name in _IDENTITY_SLOTS or slot.range in class_names:
                continue
            rng = slot.range or "string"
            attributes[slot.name] = Attribute(slot.name, rng, enums.get(rng))
        classes[name] = OntologyClass(
            name=name,
            description=(cls.description or "").strip(),
            abstract=bool(cls.abstract),
            ancestors=frozenset(view.class_ancestors(name)),
            skos_scheme=scheme,
            attributes=attributes,
        )

    for name, slot in view.all_slots().items():
        if slot.range not in class_names:
            continue
        card_ann = slot.annotations.get("cardinality") if slot.annotations else None
        raw = card_ann.value if card_ann else None
        card: Cardinality = "multi"
        if raw in ("single", "multi", "append"):
            card = raw
        else:
            problems.append(f"relation {name} declares no valid cardinality (single, multi or append)")
        if not slot.description:
            problems.append(f"relation {name} has no description")
        domain = slot.domain or _owner(view, name, all_classes)
        if domain is None:
            problems.append(f"relation {name} has no domain and no class uses it")
            continue
        relations[name] = Relation(name, (slot.description or "").strip(), domain, slot.range, card)

    schema = view.schema
    return Ontology(
        name=schema.name,
        version=schema.version,
        classes=classes,
        relations=relations,
        problems=tuple(problems),
    )


def _owner(view: SchemaView, slot: str, classes: dict[str, object]) -> str | None:
    owners = [c for c in classes if slot in (view.get_class(c).slots or [])]
    return owners[0] if len(owners) == 1 else None
