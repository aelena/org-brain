"""Checks every parser runs in its own CI.

- ``check_document``: a ``ParsedDocument`` is well formed.
- ``check_parser``: a ``ParserSpec`` builds a parser that keeps the contract on
  sample items.
- ``assert_golden``: output matches the golden files (set ``UPDATE_GOLDENS=1``
  to rewrite them deliberately).
- ``check_version_bump``: the version change matches what changed in the
  goldens, with the fixed semver meaning of parser versions.
- ``check_release``: the same rule against the snapshot of the last released
  version kept next to the parser (``releases/<version>.json``); set
  ``RECORD_RELEASE=1`` when releasing to write the new snapshot.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from brain_parser_sdk import CONTRACT, ParsedDocument, Parser, ParserSpec, RawItem

__all__ = [
    "Release",
    "assert_golden",
    "check_document",
    "check_parser",
    "check_release",
    "check_version_bump",
    "release_from_goldens",
    "render_golden",
]


def check_document(doc: ParsedDocument) -> list[str]:
    """Problems with a parsed document; an empty list means it keeps the contract."""
    problems: list[str] = []
    seen: set[str] = set()
    for section in doc.sections:
        if section.section_key in seen:
            problems.append(f"duplicate section_key: {section.section_key!r}")
        seen.add(section.section_key)
    total = sum(len(s.markdown) for s in doc.sections)
    if doc.stats.chars != total:
        problems.append(f"stats.chars is {doc.stats.chars} but the sections hold {total} characters")
    if doc.stats.pages == 0 and total:
        problems.append("stats.pages is 0 for a document with text")
    return problems


async def check_parser(
    spec: ParserSpec,
    supported: Iterable[RawItem],
    unsupported: Iterable[RawItem] = (),
    options: Mapping[str, Any] | None = None,
    needs: Mapping[str, Any] | None = None,
) -> list[str]:
    """Build the parser from its spec and check it on sample items.

    ``supported`` must be accepted by ``supports`` and parse into valid
    documents; ``unsupported`` must be rejected by ``supports``.
    """
    problems: list[str] = []
    if spec.contract != CONTRACT:
        problems.append(f"{spec.name} speaks contract {spec.contract}; this SDK, {CONTRACT}")
    missing = [n for n in spec.needs if n not in (needs or {})]
    if missing:
        return [*problems, f"provide the collaborators the spec needs: {missing}"]
    parser = spec.factory(**(options or {}), **{n: (needs or {})[n] for n in spec.needs})
    if not isinstance(parser, Parser):
        return [*problems, f"factory of {spec.name} did not return a Parser"]
    for item in supported:
        if not parser.supports(item):
            problems.append(f"{item.name}: supports() is False for an item it should parse")
            continue
        doc = await parser.parse(item)
        problems.extend(f"{item.name}: {p}" for p in check_document(doc))
    for item in unsupported:
        if parser.supports(item):
            problems.append(f"{item.name}: supports() is True for an item it should reject")
    return problems


def render_golden(doc: ParsedDocument) -> str:
    """Deterministic text form of a document, compared against ``*.expected.md``."""
    parts = []
    for s in doc.sections:
        path = " > ".join(s.heading_path)
        parts.append(f"<!-- section: {s.section_key} | {path} -->\n{s.markdown.rstrip()}\n")
    return "\n".join(parts)


def assert_golden(doc: ParsedDocument, golden_dir: Path, name: str, *, update: bool | None = None) -> None:
    """Compare ``doc`` with ``<name>.expected.md`` and ``<name>.section_keys.json``.

    With ``update`` (or ``UPDATE_GOLDENS=1``) the files are rewritten instead.
    """
    if update is None:
        update = os.environ.get("UPDATE_GOLDENS") == "1"
    md_path = golden_dir / f"{name}.expected.md"
    keys_path = golden_dir / f"{name}.section_keys.json"
    rendered = render_golden(doc)
    keys = [s.section_key for s in doc.sections]
    if update:
        md_path.write_text(rendered, encoding="utf-8", newline="\n")
        keys_path.write_text(
            json.dumps(keys, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
        )
        return
    expected_keys = json.loads(keys_path.read_text(encoding="utf-8"))
    assert keys == expected_keys, (
        f"{name}: section_key changed; that is a major version and a new section_scheme."
        f"\nexpected {expected_keys}\ngot      {keys}"
    )
    expected_md = md_path.read_text(encoding="utf-8")
    assert rendered == expected_md, f"{name}: Markdown differs from {md_path.name}"


class Release(BaseModel):
    """What one version of a parser produced on its golden inputs."""

    version: str
    section_scheme: int
    section_keys: dict[str, list[str]] = Field(description="Golden name -> section keys.")
    markdown: dict[str, str] = Field(description="Golden name -> rendered output.")


_SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)")


def _parse(version: str) -> tuple[int, int, int]:
    match = _SEMVER.match(version)
    if not match:
        raise ValueError(f"not a semver version: {version!r}")
    major, minor, patch = (int(g) for g in match.groups())
    return major, minor, patch


def check_version_bump(previous: Release, current: Release) -> list[str]:
    """Problems with the version change from ``previous`` to ``current``

    - patch: nothing observable changes (same Markdown, same keys);
    - minor: Markdown may change, keys may not;
    - major: keys may change, and then ``section_scheme`` must go up.
    """
    old, new = _parse(previous.version), _parse(current.version)
    common = previous.section_keys.keys() & current.section_keys.keys()
    keys_changed = any(previous.section_keys[g] != current.section_keys[g] for g in common)
    md_changed = any(previous.markdown.get(g) != current.markdown.get(g) for g in common)
    problems: list[str] = []
    if new <= old:
        problems.append(f"version {current.version} is not greater than {previous.version}")
    major_bump = new[0] > old[0]
    minor_bump = major_bump or (new[0] == old[0] and new[1] > old[1])
    if keys_changed:
        if not major_bump:
            problems.append("section keys changed: that requires a major version")
        if current.section_scheme <= previous.section_scheme:
            problems.append("section keys changed: section_scheme must go up")
    elif current.section_scheme != previous.section_scheme and not major_bump:
        problems.append("section_scheme changed without a major version")
    if md_changed and not minor_bump:
        problems.append("Markdown changed: that requires at least a minor version")
    return problems


def release_from_goldens(golden_dir: Path, version: str, section_scheme: int) -> Release:
    """The ``Release`` the golden files in ``golden_dir`` describe."""
    keys = {
        p.name.removesuffix(".section_keys.json"): json.loads(p.read_text(encoding="utf-8"))
        for p in sorted(golden_dir.glob("*.section_keys.json"))
    }
    markdown = {
        p.name.removesuffix(".expected.md"): p.read_text(encoding="utf-8")
        for p in sorted(golden_dir.glob("*.expected.md"))
    }
    return Release(version=version, section_scheme=section_scheme, section_keys=keys, markdown=markdown)


def check_release(
    golden_dir: Path,
    releases_dir: Path,
    version: str,
    section_scheme: int,
    *,
    record: bool | None = None,
) -> list[str]:
    """Check the current goldens and version against the last released snapshot.

    - Same version as the last snapshot: nothing observable may have changed.
    - Newer version: ``check_version_bump`` against that snapshot.
    - ``record`` (or ``RECORD_RELEASE=1``) writes ``<version>.json`` once the
      checks pass; do it in the commit that releases the version.
    """
    if record is None:
        record = os.environ.get("RECORD_RELEASE") == "1"
    current = release_from_goldens(golden_dir, version, section_scheme)
    if not current.section_keys:
        return [f"no golden files in {golden_dir}"]
    snapshots = sorted(
        (Release.model_validate_json(p.read_text(encoding="utf-8")) for p in releases_dir.glob("*.json")),
        key=lambda r: _parse(r.version),
    )
    problems: list[str] = []
    if snapshots:
        last = snapshots[-1]
        if _parse(version) == _parse(last.version):
            if current != last:
                problems.append(
                    f"output differs from the released {last.version}: raise the version "
                    "(patch, minor or major as check_version_bump explains)"
                )
            return problems
        problems = check_version_bump(last, current)
    elif not record:
        problems.append(f"no release snapshot in {releases_dir}: record one with RECORD_RELEASE=1")
    if record and not problems:
        releases_dir.mkdir(parents=True, exist_ok=True)
        (releases_dir / f"{version}.json").write_text(
            current.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n"
        )
    return problems
