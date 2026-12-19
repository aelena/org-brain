"""Compiling a resolved pack against the parsers installed in this deployment.

``compile_pack`` fails with every problem at once: static problems of the pack
(``check_pack``), parsers missing or outside the required range, and options a
parser factory does not accept. A pack that compiles can select and run a
parser for any item its rules match.
"""

from __future__ import annotations

import inspect
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from brain_parser_sdk import ParsedDocument, Parser, RawItem
from packaging.specifiers import SpecifierSet
from packaging.version import InvalidVersion, Version

from company_brain.deps import Deps
from company_brain.errors import ConfigError, NoParserError
from company_brain.packs.check import check_pack
from company_brain.packs.loader import ResolvedPack
from company_brain.packs.model import FallbackWhen, ParserRule, RelationTuning, RetrievalProfile
from company_brain.packs.ontology import Ontology
from company_brain.packs.structural import StructuralRules
from company_brain.packs.taxonomy import Taxonomy
from company_brain.parsers.registry import InstalledParser

_ITEM_FIELDS = ("source_type", "mime_type", "name")


@dataclass(frozen=True)
class BuiltParser:
    parser: Parser
    info: InstalledParser

    @property
    def label(self) -> str:
        return f"{self.info.spec.name}@{self.info.version}"


@dataclass(frozen=True)
class CompiledRule:
    rule: ParserRule
    main: BuiltParser
    fallback: BuiltParser | None


@dataclass(frozen=True)
class ParseOutcome:
    document: ParsedDocument
    parser: InstalledParser
    fallback_reason: str | None = None
    """Why the fallback ran (``error``, ``empty``, ``thin``), or None if the main parser's output was kept."""

    @property
    def section_scheme(self) -> int:
        return self.parser.spec.section_scheme


def _field(item: RawItem, key: str) -> str | None:
    if key in _ITEM_FIELDS:
        value: Any = getattr(item, key)
    else:
        value = item.metadata.get(key)
    return None if value is None else str(value)


class ParserSelector:
    """The rule with most ``match`` keys wins; on a tie, the first one (the inheriting pack's)."""

    def __init__(self, rules: list[CompiledRule]) -> None:
        self._rules = sorted(rules, key=lambda r: -len(r.rule.match))

    @property
    def rules(self) -> list[CompiledRule]:
        return list(self._rules)

    def select(self, item: RawItem) -> CompiledRule:
        for compiled in self._rules:
            matches = all(_field(item, k) == v for k, v in compiled.rule.match.items())
            if matches and compiled.main.parser.supports(item):
                return compiled
        raise NoParserError(f"no parser for {item.source_type}/{item.mime_type}: {item.name}")


def _needs_fallback(doc: ParsedDocument, when: FallbackWhen) -> str | None:
    if when.empty and not any(s.markdown.strip() for s in doc.sections):
        return "empty"
    pages, floor = doc.stats.pages, when.min_chars_per_page
    if floor and pages and doc.stats.chars / pages < floor:
        return "thin"
    return None


async def parse_with_fallback(compiled: CompiledRule, item: RawItem) -> ParseOutcome:
    """Run the main parser; run the fallback when it fails or its output is empty or thin."""
    when = compiled.rule.fallback_when
    try:
        doc = await compiled.main.parser.parse(item)
    except Exception:
        if compiled.fallback is None or not when.on_error:
            raise
        reason: str | None = "error"
    else:
        reason = _needs_fallback(doc, when)
        if reason is None or compiled.fallback is None:
            return ParseOutcome(doc, compiled.main.info)
    assert compiled.fallback is not None
    return ParseOutcome(await compiled.fallback.parser.parse(item), compiled.fallback.info, reason)


@dataclass(frozen=True)
class CompiledPack:
    resolved: ResolvedPack
    ontology: Ontology
    taxonomy: Taxonomy
    parsers: ParserSelector
    structural: StructuralRules
    relations: Mapping[str, RelationTuning]
    retrieval: RetrievalProfile
    extraction_prompt: str

    @property
    def ref(self) -> str:
        return self.resolved.ref


def check_installed(resolved: ResolvedPack, installed: Mapping[str, InstalledParser]) -> list[str]:
    """Problems with the installed versions of the parsers the pack requires."""
    problems = []
    for name, spec in resolved.requires_parsers.items():
        have = installed.get(name)
        if have is None:
            problems.append(f"requires parser {name} {spec}; none is installed and allowed")
            continue
        try:
            ok = Version(have.version) in SpecifierSet(spec, prereleases=True)
        except InvalidVersion:
            ok = False
        if not ok:
            problems.append(f"requires parser {name} {spec}; installed: {have.version} ({have.distribution})")
    return problems


def compile_pack(
    resolved: ResolvedPack, installed: Mapping[str, InstalledParser], deps: Deps
) -> CompiledPack:
    report = check_pack(resolved)
    problems = [*report.problems, *check_installed(resolved, installed)]
    rules: list[CompiledRule] = []
    if not problems:
        for rule in resolved.parsers:
            main = _build(rule.use, rule.options, installed, deps, problems)
            fallback = _build(rule.fallback, rule.fallback_options, installed, deps, problems)
            if main is not None:
                rules.append(CompiledRule(rule, main, fallback))
    if problems or report.ontology is None or report.taxonomy is None:
        raise ConfigError(f"{resolved.ref} does not compile", problems)
    return CompiledPack(
        resolved=resolved,
        ontology=report.ontology,
        taxonomy=report.taxonomy,
        parsers=ParserSelector(rules),
        structural=resolved.structural,
        relations=resolved.relations,
        retrieval=resolved.retrieval,
        extraction_prompt=resolved.extraction_prompt,
    )


def _build(
    name: str | None,
    options: Mapping[str, Any],
    installed: Mapping[str, InstalledParser],
    deps: Deps,
    problems: list[str],
) -> BuiltParser | None:
    if name is None:
        return None
    info = installed[name]
    try:
        needs = deps.provide(info.spec.needs)
    except ConfigError as exc:
        problems.append(f"parser {name}: {exc}")
        return None
    clash = set(options) & set(needs)
    if clash:
        problems.append(f"parser {name}: options cannot set collaborators {sorted(clash)}")
        return None
    try:
        inspect.signature(info.spec.factory).bind(**options, **needs)
    except TypeError as exc:
        problems.append(f"parser {name}: options {dict(options)} not accepted: {exc}")
        return None
    try:
        parser = info.spec.factory(**options, **needs)
    except (TypeError, ValueError) as exc:
        problems.append(f"parser {name}: {exc}")
        return None
    if not isinstance(parser, Parser):
        problems.append(f"parser {name}: its factory did not return a Parser")
        return None
    return BuiltParser(parser, info)
