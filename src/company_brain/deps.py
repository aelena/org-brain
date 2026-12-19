"""Shared collaborators, handed only to whoever asks for them by name."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from company_brain.errors import ConfigError


class Deps:
    """Built once in the composition root; ``provide`` gives each parser only what its spec ``needs``."""

    def __init__(self, **shared: Any) -> None:
        self._shared = shared

    def provide(self, needs: Iterable[str]) -> dict[str, Any]:
        needs = tuple(needs)
        missing = [n for n in needs if n not in self._shared]
        if missing:
            raise ConfigError(f"collaborators not available: {missing}")
        return {n: self._shared[n] for n in needs}

    def __contains__(self, name: str) -> bool:
        return name in self._shared
