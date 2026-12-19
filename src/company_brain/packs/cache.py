"""Compiled packs on demand, one per ``pack@version``, shared by the brains that pin it."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping

from company_brain.deps import Deps
from company_brain.packs.compile import CompiledPack, compile_pack
from company_brain.packs.loader import ResolvedPack
from company_brain.parsers.registry import InstalledParser


class PackCache:
    """A brain created at run time works without a restart: its pack compiles on first use."""

    def __init__(
        self,
        loader: Callable[[str], ResolvedPack],
        installed: Mapping[str, InstalledParser],
        deps: Deps,
    ) -> None:
        self._loader, self._installed, self._deps = loader, installed, deps
        self._compiled: dict[str, CompiledPack] = {}
        self._lock = asyncio.Lock()

    async def get(self, ref: str) -> CompiledPack:
        if ref not in self._compiled:
            async with self._lock:
                if ref not in self._compiled:
                    self._compiled[ref] = compile_pack(self._loader(ref), self._installed, self._deps)
        return self._compiled[ref]
