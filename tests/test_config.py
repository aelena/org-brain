from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine

from company_brain.cli import main
from company_brain.config import apply_config, load_config, plan_config
from company_brain.config.model import Access, BrainConfig, SourceConfig, SourceFilters
from company_brain.db.tables import brains, sources
from company_brain.errors import ConfigError
from company_brain.packs.loader import PackRepository

ROOT = Path(__file__).resolve().parent.parent
BRAINS = ROOT / "config" / "brains"

BRAIN = """\
id: br_{name}
name: {title}
pack: core@1.1.0
sources:
  - id: src_{name}_upload
    name: Uploads
    type: upload
"""


def _write(root: Path, name: str, body: str | None = None) -> Path:
    path = root / f"br_{name}.yaml"
    path.write_text(body or BRAIN.format(name=name, title=name.title()), encoding="utf-8")
    return path


# ------------------------------------------------------------------ model


def test_the_example_brain_passes(repo: PackRepository) -> None:
    found = {b.id: b for b in load_config(BRAINS, repo)}
    assert set(found) == {"br_notes_demo", "br_sales_demo"}
    assert found["br_sales_demo"].sources[0].filters.extensions == (".docx", ".md", ".pdf", ".pptx")


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"pack": "sales@0"}, "exact version"),
        ({"pack": "sales"}, "exact version"),
        ({"language": "klingon"}, "text search configuration"),
        ({"id": "sales"}, "String should match pattern"),
        ({"surprise": 1}, "Extra inputs are not permitted"),
        (
            {"sources": [{"id": "src_aa", "name": "a", "type": "upload"}] * 2},
            "source ids repeat",
        ),
    ],
)
def test_brain_model_rejects(fields: dict[str, object], message: str) -> None:
    data = {"id": "br_x1", "name": "X", "pack": "core@1.1.0", **fields}
    with pytest.raises(ValidationError, match=message):
        BrainConfig.model_validate(data)


def test_source_and_access_rules() -> None:
    with pytest.raises(ValidationError, match="no connector yet"):
        SourceConfig(id="src_sp", name="SP", type="sharepoint")
    with pytest.raises(ValidationError, match="not used by upload"):
        SourceConfig(id="src_up", name="Up", type="upload", target={"site": "x"})
    with pytest.raises(ValidationError, match="leading dot"):
        SourceFilters(extensions=("PDF",))
    with pytest.raises(ValidationError, match="takes no principals"):
        Access(mode="open", principals=("group:sales",))
    with pytest.raises(ValidationError, match="user:<id> or group:<id>"):
        Access(mode="members", principals=("sales",))
    with pytest.raises(ValidationError, match="repeat"):
        Access(mode="members", principals=("group:a", "group:a"))
    assert Access(mode="members").principals == ()
    assert Access(mode="members", principals=("user:b", "group:a")).principals == ("group:a", "user:b")


def test_load_config_collects_every_problem(tmp_path: Path, repo: PackRepository) -> None:
    _write(tmp_path, "one")
    (tmp_path / "br_wrong_name.yaml").write_text(BRAIN.format(name="two", title="Two"), encoding="utf-8")
    _write(tmp_path, "three", BRAIN.format(name="three", title="Three").replace("core@1.1.0", "core@9.9.9"))
    _write(tmp_path, "four", "id: [unclosed\n")
    (tmp_path / "br_five.yaml").write_text(
        BRAIN.format(name="five", title="Five").replace("src_five_upload", "src_one_upload"), encoding="utf-8"
    )
    with pytest.raises(ConfigError) as info:
        load_config(tmp_path, repo)
    text = "\n".join(info.value.problems)
    assert "br_wrong_name.yaml: declares id 'br_two'" in text
    assert "pack core@9.9.9" in text
    assert "br_four.yaml" in text
    assert "source src_one_upload is declared in br_five and in br_one" in text
    with pytest.raises(ConfigError, match="no brain configuration directory"):
        load_config(tmp_path / "missing")


# ------------------------------------------------------------------ database


async def test_apply_creates_then_is_idempotent(db: AsyncEngine, tmp_path: Path) -> None:
    _write(tmp_path, "one")
    _write(tmp_path, "two")
    config = load_config(tmp_path)

    plan = await plan_config(db, config)
    assert [(c.action, c.id) for c in plan.changes] == [
        ("create", "br_one"),
        ("create", "src_one_upload"),
        ("create", "br_two"),
        ("create", "src_two_upload"),
    ]
    async with db.connect() as conn:
        assert (await conn.execute(select(brains))).first() is None, "a plan writes nothing"

    await apply_config(db, config)
    again = await apply_config(db, config)
    assert {c.action for c in again.changes} == {"unchanged"}
    assert again.writes == ()
    assert again.summary() == "0 to create, 0 to update, 4 unchanged"


async def test_apply_updates_and_never_deletes(db: AsyncEngine, tmp_path: Path) -> None:
    _write(tmp_path, "one")
    path = _write(tmp_path, "two")
    await apply_config(db, load_config(tmp_path))

    path.unlink()
    _write(tmp_path, "one", BRAIN.format(name="one", title="Renamed") + "    state: disabled\n")
    plan = await apply_config(db, load_config(tmp_path))
    changes = {(c.action, c.id): c.fields for c in plan.changes}
    assert changes[("update", "br_one")] == ("name",)
    assert changes[("update", "src_one_upload")] == ("state",)
    assert ("not_in_config", "br_two") in changes
    assert ("not_in_config", "src_two_upload") in changes
    assert "2 in the database but not in the configuration" in plan.summary()
    assert "update        brain br_one (name)" in [str(c) for c in plan.changes]

    async with db.connect() as conn:
        rows = {r.id: r for r in await conn.execute(select(brains))}
        assert rows["br_one"].name == "Renamed"
        assert rows["br_one"].updated_at > rows["br_one"].created_at
        assert "br_two" in rows, "applying never deletes"
        state = await conn.scalar(select(sources.c.state).where(sources.c.id == "src_one_upload"))
        assert state == "disabled"


async def test_what_cannot_change(db: AsyncEngine, tmp_path: Path) -> None:
    _write(tmp_path, "one")
    _write(tmp_path, "two")
    await apply_config(db, load_config(tmp_path))
    async with db.begin() as conn:
        await conn.execute(update(sources).where(sources.c.id == "src_two_upload").values(type="legacy"))
        await conn.execute(update(sources).where(sources.c.id == "src_one_upload").values(brain_id="br_two"))
    with pytest.raises(ConfigError) as info:
        await apply_config(db, load_config(tmp_path))
    text = "\n".join(info.value.problems)
    assert "source src_one_upload belongs to br_two; it cannot move to br_one" in text
    assert "source src_two_upload is of type legacy" in text


# ------------------------------------------------------------------ CLI


def test_cli_config_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    packs = str(ROOT / "domain-packs")
    assert main(["config", "check", str(BRAINS), "--packs", packs]) == 0
    assert "2 brains pass" in capsys.readouterr().out
    _write(tmp_path, "bad", "id: nope\n")
    assert main(["config", "check", str(tmp_path), "--packs", packs]) == 1
    assert "FAIL" in capsys.readouterr().out


def test_cli_config_apply(
    empty_database_url: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("BRAIN_DATABASE_URL", empty_database_url)
    args = ["config", "apply", str(BRAINS), "--packs", str(ROOT / "domain-packs")]
    assert main(args) == 0
    out = capsys.readouterr().out
    assert "create        brain br_sales_demo" in out
    assert "dry run: nothing written" in out
    assert main([*args, "--apply"]) == 0
    assert "4 to create" in capsys.readouterr().out
    assert main([*args, "--apply"]) == 0
    assert "0 to create, 0 to update, 4 unchanged" in capsys.readouterr().out


def test_cli_config_apply_without_database(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("BRAIN_DATABASE_URL", raising=False)
    assert main(["config", "apply", str(BRAINS), "--packs", str(ROOT / "domain-packs")]) == 1
    assert "BRAIN_DATABASE_URL" in capsys.readouterr().err
