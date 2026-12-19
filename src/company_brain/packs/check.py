"""Static checks of a resolved pack: everything that needs no installed parser."""

from __future__ import annotations

from dataclasses import dataclass, field

from company_brain.errors import ConfigError
from company_brain.packs.loader import ResolvedPack
from company_brain.packs.ontology import Ontology, load_ontology
from company_brain.packs.structural import validate_structural
from company_brain.packs.taxonomy import Taxonomy, load_taxonomies


@dataclass
class PackReport:
    ref: str
    ontology: Ontology | None = None
    taxonomy: Taxonomy | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def summary(self) -> str:
        if self.ontology is None or self.taxonomy is None:
            return self.ref
        return (
            f"{self.ref}: {len(self.ontology.classes)} classes, {len(self.ontology.relations)} relations, "
            f"{len(self.taxonomy.schemes)} SKOS schemes, {self.taxonomy.triples} triples"
        )


def check_pack(resolved: ResolvedPack) -> PackReport:
    """Every problem of the pack that can be found without installed parsers."""
    report = PackReport(resolved.ref)
    problems = report.problems
    pack = resolved.pack

    for rule in resolved.parsers:
        for name in (rule.use, rule.fallback):
            if name and name not in resolved.requires_parsers:
                problems.append(f"parser rule {rule.match}: {name!r} is not in requires_parsers")

    if not resolved.extraction_prompt:
        problems.append("no extraction instructions (extraction_prompt) in the pack or its imports")

    try:
        ontology = load_ontology(resolved.ontology_path)
        taxonomy = load_taxonomies(resolved.taxonomy_paths)
    except ConfigError as exc:
        problems += exc.problems
        return report
    report.ontology, report.taxonomy = ontology, taxonomy
    problems += [f"ontology: {p}" for p in ontology.problems]

    for name in resolved.relations:
        if name not in ontology.relations:
            problems.append(f"relations: {name!r} is not a relation of the ontology")

    for cls in ontology.classes.values():
        if cls.skos_scheme is None:
            continue
        scheme = taxonomy.schemes.get(cls.skos_scheme)
        if scheme is None:
            problems.append(
                f"class {cls.name}: skos_scheme {cls.skos_scheme} is not in the pack's taxonomies"
            )
        elif not scheme.concepts:
            problems.append(f"class {cls.name}: scheme {cls.skos_scheme} has no concepts")

    problems += validate_structural(resolved.structural, ontology)

    if pack.imports:  # a vertical, not a base pack: it must be evaluable
        for path in (pack.eval.questions, pack.eval.probe):
            if not (resolved.directory / path).is_file():
                problems.append(f"eval: {path} is missing")
    return report
