"""SKOS taxonomies of a domain pack: schemes, concepts, labels and hierarchy."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from rdflib import Graph, Literal
from rdflib.namespace import RDF, SKOS

from company_brain.errors import ConfigError


def label_key(text: str) -> str:
    """Normalised form used to match a label: no accents, no case, single spaces."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9+#]+", " ", ascii_text.lower()).strip()


@dataclass(frozen=True)
class Concept:
    iri: str
    scheme: str
    pref_labels: dict[str, str]
    """Language -> preferred label."""
    alt_labels: tuple[str, ...]
    notation: str | None
    broader: tuple[str, ...]
    narrower: tuple[str, ...]

    def label(self, lang: str = "es") -> str:
        return self.pref_labels.get(lang) or next(iter(self.pref_labels.values()), self.iri)


@dataclass
class Scheme:
    iri: str
    label: str
    concepts: dict[str, Concept] = field(default_factory=dict)


@dataclass
class Taxonomy:
    schemes: dict[str, Scheme]
    triples: int

    def resolve(self, scheme: str, text: str) -> Concept | None:
        """The concept of ``scheme`` whose preferred or alternative label is ``text``."""
        wanted = label_key(text)
        if not wanted:
            return None
        found = self.schemes.get(scheme)
        if found is None:
            return None
        for concept in found.concepts.values():
            labels = [*concept.pref_labels.values(), *concept.alt_labels]
            if concept.notation:
                labels.append(concept.notation)
            if any(label_key(label) == wanted for label in labels):
                return concept
        return None

    def descendants(self, concept_iri: str) -> list[str]:
        """The concept and every narrower concept, depth first, for query expansion."""
        index = {c.iri: c for s in self.schemes.values() for c in s.concepts.values()}
        out: list[str] = []
        stack = [concept_iri]
        while stack:
            iri = stack.pop()
            if iri in out or iri not in index:
                continue
            out.append(iri)
            stack.extend(reversed(index[iri].narrower))
        return out


def load_taxonomies(paths: Iterable[Path]) -> Taxonomy:
    graph = Graph()
    for path in paths:
        if not path.is_file():
            raise ConfigError(f"taxonomy not found: {path}")
        try:
            graph.parse(path, format="turtle")
        except Exception as exc:  # rdflib raises parser-specific types
            raise ConfigError(f"cannot parse taxonomy {path}: {exc}") from exc

    schemes: dict[str, Scheme] = {}
    for s in graph.subjects(RDF.type, SKOS.ConceptScheme):
        label = graph.value(s, SKOS.prefLabel)
        schemes[str(s)] = Scheme(iri=str(s), label=str(label) if label else str(s))

    for c in set(graph.subjects(RDF.type, SKOS.Concept)):
        prefs: dict[str, str] = {}
        for lit in graph.objects(c, SKOS.prefLabel):
            if isinstance(lit, Literal):
                prefs[lit.language or ""] = str(lit)
        broader = {str(o) for o in graph.objects(c, SKOS.broader)}
        broader |= {str(s) for s in graph.subjects(SKOS.narrower, c)}
        narrower = {str(o) for o in graph.objects(c, SKOS.narrower)}
        narrower |= {str(s) for s in graph.subjects(SKOS.broader, c)}
        notation = graph.value(c, SKOS.notation)
        for scheme in graph.objects(c, SKOS.inScheme):
            if str(scheme) not in schemes:
                continue
            concept = Concept(
                iri=str(c),
                scheme=str(scheme),
                pref_labels=prefs,
                alt_labels=tuple(sorted(str(o) for o in graph.objects(c, SKOS.altLabel))),
                notation=str(notation) if notation is not None else None,
                broader=tuple(sorted(broader)),
                narrower=tuple(sorted(narrower)),
            )
            schemes[str(scheme)].concepts[str(c)] = concept
    return Taxonomy(schemes=schemes, triples=len(graph))


__all__ = ["Concept", "Scheme", "Taxonomy", "label_key", "load_taxonomies"]
