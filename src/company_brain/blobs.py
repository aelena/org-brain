"""Where original files live. Local folder first; an object store later, behind the same protocol.

Keys are content-addressed by the connectors (``<brain>/<source>/<sha256><ext>``),
so writing the same bytes twice is harmless and nothing is ever overwritten
with different content.
"""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
from pathlib import Path
from typing import Protocol

from company_brain.errors import BrainError

__all__ = ["BLOB_DIR_ENV", "BlobStore", "LocalBlobStore", "blob_key"]

BLOB_DIR_ENV = "BRAIN_BLOB_DIR"
_KEY = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*(/[A-Za-z0-9_][A-Za-z0-9_.-]*)*$")


def blob_key(brain_id: str, source_id: str, sha256: str, suffix: str) -> str:
    return f"{brain_id}/{source_id}/{sha256}{suffix.lower()}"


class BlobStore(Protocol):
    async def put(self, key: str, data: bytes) -> None: ...
    async def get(self, key: str) -> bytes: ...


class LocalBlobStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, key: str) -> Path:
        if not _KEY.match(key) or ".." in key.split("/"):
            raise BrainError(f"invalid blob key {key!r}")
        return self.root / key

    def _put(self, key: str, data: bytes) -> None:
        path = self._path(key)
        if path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    async def put(self, key: str, data: bytes) -> None:
        await asyncio.to_thread(self._put, key, data)

    async def get(self, key: str) -> bytes:
        path = self._path(key)
        try:
            return await asyncio.to_thread(path.read_bytes)
        except FileNotFoundError as exc:
            raise BrainError(f"blob {key} not found in {self.root}") from exc
