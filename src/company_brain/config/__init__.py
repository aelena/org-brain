"""Brains and sources as configuration in the repository (decision D-18).

``load_config`` reads and checks the YAML; ``plan_config`` compares it with the
database; ``apply_config`` writes the plan in one transaction. Applying never
deletes: a brain or source that is in the database and not in the YAML is
reported, and retiring one is ``state: archived`` / ``state: disabled``.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import ValidationError
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from company_brain.config.model import BrainConfig, SourceConfig
from company_brain.db.tables import brains, sources
from company_brain.errors import ConfigError
from company_brain.packs.loader import PackRepository

__all__ = ["BrainConfig", "Change", "Plan", "SourceConfig", "apply_config", "load_config", "plan_config"]

Action = Literal["create", "update", "unchanged", "not_in_config"]

_BRAIN_FIELDS = ("name", "description", "pack_ref", "language", "state", "access")

# Serialises concurrent applies (two deploys at once) without locking tables.
_APPLY_LOCK = 0x6272_6169_6E63_6667  # "braincfg"


def load_config(root: Path, packs: PackRepository | None = None) -> list[BrainConfig]:
    """Every ``*.yaml`` under ``root``, checked. Raises one ``ConfigError`` listing every problem."""
    if not root.is_dir():
        raise ConfigError(f"no brain configuration directory {root}")
    problems: list[str] = []
    found: list[BrainConfig] = []
    for path in sorted(root.glob("*.yaml")):
        try:
            brain = BrainConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
        except (yaml.YAMLError, ValidationError) as exc:
            problems.append(f"{path.name}: {exc}")
            continue
        if path.stem != brain.id:
            problems.append(f"{path.name}: declares id {brain.id!r}; the file must be named {brain.id}.yaml")
        if packs is not None:
            try:
                packs.resolve(brain.pack)
            except ConfigError as exc:
                problems.append(f"{path.name}: pack {brain.pack}: {exc}")
        found.append(brain)
    owners: dict[str, str] = {}
    for brain in found:
        for source in brain.sources:
            if source.id in owners:
                problems.append(f"source {source.id} is declared in {owners[source.id]} and in {brain.id}")
            owners.setdefault(source.id, brain.id)
    if problems:
        raise ConfigError("brain configuration has problems", problems)
    return found


@dataclass(frozen=True)
class Change:
    action: Action
    table: Literal["brains", "sources"]
    id: str
    fields: tuple[str, ...] = ()
    values: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    def __str__(self) -> str:
        what = "brain " if self.table == "brains" else "  source "
        detail = f" ({', '.join(self.fields)})" if self.fields else ""
        return f"{self.action:<14}{what}{self.id}{detail}"


@dataclass(frozen=True)
class Plan:
    changes: tuple[Change, ...]

    @property
    def writes(self) -> tuple[Change, ...]:
        return tuple(c for c in self.changes if c.action in ("create", "update"))

    def summary(self) -> str:
        counts = {a: sum(c.action == a for c in self.changes) for a in ("create", "update", "unchanged")}
        extra = sum(c.action == "not_in_config" for c in self.changes)
        tail = f", {extra} in the database but not in the configuration" if extra else ""
        create, update_, same = counts["create"], counts["update"], counts["unchanged"]
        return f"{create} to create, {update_} to update, {same} unchanged{tail}"


def _brain_row(brain: BrainConfig) -> dict[str, Any]:
    return {
        "name": brain.name,
        "description": brain.description,
        "pack_ref": brain.pack,
        "language": brain.language,
        "state": brain.state,
        "access": brain.access.model_dump(mode="json"),
    }


def _source_row(brain_id: str, source: SourceConfig) -> dict[str, Any]:
    return {
        "brain_id": brain_id,
        "name": source.name,
        "type": source.type,
        "target": source.target,
        "filters": source.filters.model_dump(mode="json"),
        "state": source.state,
    }


def _diff(
    table: Literal["brains", "sources"],
    wanted: dict[str, dict[str, Any]],
    current: dict[str, dict[str, Any]],
) -> Iterable[Change]:
    for id_, row in wanted.items():
        if id_ not in current:
            yield Change("create", table, id_, values=row)
            continue
        changed = tuple(k for k, v in row.items() if current[id_][k] != v)
        yield Change("update" if changed else "unchanged", table, id_, changed, row)
    for id_ in sorted(set(current) - set(wanted)):
        yield Change("not_in_config", table, id_)


async def _plan(conn: AsyncConnection, config: list[BrainConfig]) -> Plan:
    brain_cols = [brains.c[k] for k in _BRAIN_FIELDS]
    current_brains = {r.id: dict(r._mapping) for r in await conn.execute(select(brains.c.id, *brain_cols))}
    current_sources = {
        r.id: dict(r._mapping)
        for r in await conn.execute(
            select(sources.c.id, sources.c.brain_id, sources.c.name, sources.c.type,
                   sources.c.target, sources.c.filters, sources.c.state)
        )
    }  # fmt: skip
    wanted_sources = {s.id: _source_row(b.id, s) for b in config for s in b.sources}

    problems = []
    for id_, row in wanted_sources.items():
        now = current_sources.get(id_)
        if now is None:
            continue
        if now["brain_id"] != row["brain_id"]:
            problems.append(f"source {id_} belongs to {now['brain_id']}; it cannot move to {row['brain_id']}")
        if now["type"] != row["type"]:
            problems.append(f"source {id_} is of type {now['type']}; declare a new source for {row['type']}")
    if problems:
        raise ConfigError("the configuration changes what cannot change", problems)

    brain_changes = list(_diff("brains", {b.id: _brain_row(b) for b in config}, current_brains))
    source_changes = list(_diff("sources", wanted_sources, current_sources))
    ordered: list[Change] = []
    for change in brain_changes:
        ordered.append(change)
        ordered.extend(
            c
            for c in source_changes
            if (c.values.get("brain_id") or current_sources.get(c.id, {}).get("brain_id")) == change.id
        )
    seen = {(c.table, c.id) for c in ordered}
    ordered.extend(c for c in source_changes if (c.table, c.id) not in seen)
    return Plan(tuple(ordered))


async def plan_config(engine: AsyncEngine, config: list[BrainConfig]) -> Plan:
    async with engine.connect() as conn:
        return await _plan(conn, config)


async def apply_config(engine: AsyncEngine, config: list[BrainConfig]) -> Plan:
    """Write the plan in one transaction. Never deletes anything."""
    async with engine.begin() as conn:
        await conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _APPLY_LOCK})
        plan = await _plan(conn, config)
        for change in plan.writes:
            table = brains if change.table == "brains" else sources
            if change.action == "create":
                await conn.execute(insert(table).values(id=change.id, **change.values))
            else:
                values = {k: change.values[k] for k in change.fields}
                await conn.execute(
                    update(table).where(table.c.id == change.id).values(**values, updated_at=func.now())
                )
        return plan
