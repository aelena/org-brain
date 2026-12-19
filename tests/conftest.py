from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from company_brain.packs.loader import PackRepository

ROOT = Path(__file__).resolve().parent.parent
PACKS = ROOT / "domain-packs"


@pytest.fixture(scope="session")
def repo() -> PackRepository:
    return PackRepository(PACKS)


@pytest.fixture
def packs_copy(tmp_path: Path) -> Path:
    """A writable copy of the example packs, for tests that break them."""
    target = tmp_path / "domain-packs"
    shutil.copytree(PACKS, target, ignore=shutil.ignore_patterns("generated"))
    return target
