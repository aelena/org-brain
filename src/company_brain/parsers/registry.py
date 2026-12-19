"""Discovery of installed parser distributions through entry points.

Only distributions on the allowlist are loaded, and the check happens before
``EntryPoint.load()``: loading an entry point runs its code.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path

import yaml
from brain_parser_sdk import CONTRACT, ENTRY_POINT_GROUP, ParserSpec
from packaging.utils import canonicalize_name
from pydantic import BaseModel, ConfigDict, ValidationError

from company_brain.errors import ConfigError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class InstalledParser:
    spec: ParserSpec
    distribution: str
    version: str


class AllowedParsers(BaseModel):
    """``config/parsers/allowed.yaml``."""

    model_config = ConfigDict(extra="forbid")
    distributions: list[str]


def load_allowed(path: Path) -> set[str]:
    try:
        data = AllowedParsers.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    except FileNotFoundError as exc:
        raise ConfigError(f"parser allowlist not found: {path}") from exc
    except (yaml.YAMLError, ValidationError) as exc:
        raise ConfigError(f"invalid parser allowlist {path}: {exc}") from exc
    return {canonicalize_name(d) for d in data.distributions}


def discover_parsers(
    allowed: Iterable[str],
    eps: Callable[[], Iterable[EntryPoint]] | None = None,
) -> dict[str, InstalledParser]:
    """Parsers installed by allowed distributions, by the name packs use."""
    allow = {canonicalize_name(a) for a in allowed}
    found: dict[str, InstalledParser] = {}
    for ep in eps() if eps else entry_points(group=ENTRY_POINT_GROUP):
        if ep.dist is None:
            logger.warning("parser entry point %s has no distribution: ignored", ep.name)
            continue
        dist = canonicalize_name(ep.dist.name)
        if dist not in allow:
            logger.warning("parser %s from %s is not allowed: ignored, not loaded", ep.name, dist)
            continue
        spec = ep.load()
        if not isinstance(spec, ParserSpec):
            raise ConfigError(f"{dist}: entry point {ep.name} is not a ParserSpec")
        if spec.contract != CONTRACT:
            raise ConfigError(f"{dist} speaks parser contract {spec.contract}; the core speaks {CONTRACT}")
        if spec.name in found:
            raise ConfigError(
                f"parser {spec.name!r} provided twice: {found[spec.name].distribution} and {dist}"
            )
        found[spec.name] = InstalledParser(spec=spec, distribution=dist, version=ep.dist.version)
    return found
