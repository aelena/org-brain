"""``brain``: command-line checks for domain packs and parsers.

brain packs check [ROOT] [--pack NAME]     static checks, no parsers needed (CI)
brain packs compile REF [--root] [--allowed]
                                           compile against the installed parsers
brain parsers list [--allowed]             installed parsers and whether they are allowed
brain parsers schema                       JSON Schema of the parser contract
brain config check [ROOT] [--packs DIR]    brains and sources in YAML, checked
brain config apply [ROOT] [--packs DIR] [--apply]
                                           show (or write) what changes in the database
brain db upgrade [--revision REV]          apply migrations (BRAIN_DATABASE_URL)
brain db current                           the database's revision and the latest one
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from importlib.metadata import entry_points
from pathlib import Path

from brain_parser_sdk import ENTRY_POINT_GROUP, contract_schemas
from packaging.utils import canonicalize_name

from company_brain.deps import Deps
from company_brain.errors import ConfigError
from company_brain.packs.check import check_pack
from company_brain.packs.compile import compile_pack
from company_brain.packs.loader import PackRepository
from company_brain.parsers.registry import discover_parsers, load_allowed

DEFAULT_ROOT = Path("domain-packs")
DEFAULT_ALLOWED = Path("config/parsers/allowed.yaml")
DEFAULT_BRAINS = Path("config/brains")


def _packs_check(args: argparse.Namespace) -> int:
    repo = PackRepository(args.root)
    names = [args.pack] if args.pack else repo.names()
    if not names:
        print(f"no packs in {args.root}", file=sys.stderr)
        return 1
    failed = 0
    for name in names:
        try:
            report = check_pack(repo.resolve(name))
        except ConfigError as exc:
            print(f"FAIL {name}\n{exc}")
            failed += 1
            continue
        status = "ok  " if report.ok else "FAIL"
        print(f"{status} {report.summary()}")
        for problem in report.problems:
            print(f"     - {problem}")
        failed += not report.ok
    print(f"{len(names) - failed} of {len(names)} packs pass")
    return 1 if failed else 0


def _packs_compile(args: argparse.Namespace) -> int:
    try:
        installed = discover_parsers(load_allowed(args.allowed))
        compiled = compile_pack(PackRepository(args.root).resolve(args.ref), installed, Deps())
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"{compiled.ref} compiles")
    for rule in compiled.parsers.rules:
        fallback = f" (fallback {rule.fallback.label})" if rule.fallback else ""
        print(f"  {rule.rule.match} -> {rule.main.label}{fallback}")
    return 0


def _parsers_list(args: argparse.Namespace) -> int:
    try:
        allowed = load_allowed(args.allowed)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    for ep in entry_points(group=ENTRY_POINT_GROUP):
        dist = canonicalize_name(ep.dist.name) if ep.dist else "?"
        version = ep.dist.version if ep.dist else "?"
        mark = "allowed" if dist in allowed else "IGNORED (not in allowlist)"
        print(f"{ep.name:<20} {dist} {version}  {mark}")
    try:
        found = discover_parsers(allowed)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    for name, info in sorted(found.items()):
        print(
            f"  {name}: section_scheme {info.spec.section_scheme}, needs {list(info.spec.needs) or 'nothing'}"
        )
    return 0


def _parsers_schema(_: argparse.Namespace) -> int:
    print(json.dumps(contract_schemas(), indent=2, ensure_ascii=False))
    return 0


def _config_check(args: argparse.Namespace) -> int:
    from company_brain.config import load_config

    try:
        config = load_config(args.root, PackRepository(args.packs))
    except ConfigError as exc:
        print(f"FAIL {exc}")
        return 1
    for brain in config:
        print(f"ok   {brain.id} ({brain.pack}, {len(brain.sources)} sources)")
    print(f"{len(config)} brains pass")
    return 0


def _config_apply(args: argparse.Namespace) -> int:
    from company_brain.config import apply_config, load_config, plan_config
    from company_brain.db import create_engine, loop_factory

    try:
        config = load_config(args.root, PackRepository(args.packs))
        engine = create_engine()
    except ConfigError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1

    async def run() -> int:
        try:
            plan = await (apply_config if args.apply else plan_config)(engine, config)
        except ConfigError as exc:
            print(f"FAIL {exc}", file=sys.stderr)
            return 1
        finally:
            await engine.dispose()
        for change in plan.changes:
            if change.action != "unchanged":
                print(change)
        print(plan.summary())
        if not args.apply and plan.writes:
            print("dry run: nothing written; add --apply to write")
        return 0

    return asyncio.run(run(), loop_factory=loop_factory())


def _db_upgrade(args: argparse.Namespace) -> int:
    from company_brain.db import upgrade

    try:
        upgrade(revision=args.revision)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"database at {args.revision}")
    return 0


def _db_current(_: argparse.Namespace) -> int:
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory
    from sqlalchemy import create_engine

    from company_brain.db import alembic_config, database_url

    try:
        url = database_url()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 1
    head = ScriptDirectory.from_config(alembic_config(url)).get_current_head()
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            current = MigrationContext.configure(conn).get_current_revision()
    finally:
        engine.dispose()
    print(f"current {current or 'none'}, latest {head}")
    return 0 if current == head else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="brain", description="Company Brain domain packs, parsers and database."
    )
    groups = parser.add_subparsers(dest="group", required=True)

    packs = groups.add_parser("packs", help="domain packs").add_subparsers(dest="command", required=True)
    check = packs.add_parser("check", help="static checks of every pack (no parsers needed)")
    check.add_argument("root", nargs="?", type=Path, default=DEFAULT_ROOT)
    check.add_argument("--pack", help="check only this pack")
    check.set_defaults(func=_packs_check)
    comp = packs.add_parser("compile", help="compile a pack against the installed parsers")
    comp.add_argument("ref", help="name, name@major or name@X.Y.Z")
    comp.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    comp.add_argument("--allowed", type=Path, default=DEFAULT_ALLOWED)
    comp.set_defaults(func=_packs_compile)

    parsers = groups.add_parser("parsers", help="parser distributions").add_subparsers(
        dest="command", required=True
    )
    lst = parsers.add_parser("list", help="installed parsers and the allowlist")
    lst.add_argument("--allowed", type=Path, default=DEFAULT_ALLOWED)
    lst.set_defaults(func=_parsers_list)
    parsers.add_parser("schema", help="JSON Schema of the parser contract").set_defaults(func=_parsers_schema)

    cfg = groups.add_parser("config", help="brains and sources").add_subparsers(dest="command", required=True)
    for name, func, help_ in (
        ("check", _config_check, "check the YAML of brains and sources"),
        ("apply", _config_apply, "compare with the database; --apply writes"),
    ):
        sub = cfg.add_parser(name, help=help_)
        sub.add_argument("root", nargs="?", type=Path, default=DEFAULT_BRAINS)
        sub.add_argument("--packs", type=Path, default=DEFAULT_ROOT, help="domain packs directory")
        if name == "apply":
            sub.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
        sub.set_defaults(func=func)

    db = groups.add_parser("db", help="database migrations").add_subparsers(dest="command", required=True)
    up = db.add_parser("upgrade", help="apply migrations to BRAIN_DATABASE_URL")
    up.add_argument("--revision", default="head")
    up.set_defaults(func=_db_upgrade)
    db.add_parser("current", help="revision of the database and the latest one").set_defaults(
        func=_db_current
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    code: int = args.func(args)
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
