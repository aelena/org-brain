# Contributing to Company Brain

Thanks for your interest. The project is pre-alpha: the design lives in
[`docs/architecture.md`](docs/architecture.md) and the code is catching up with
it phase by phase (see its Roadmap). Read the section you are touching before
opening a pull request; a change that contradicts it needs the document changed
first, in the same pull request, with the reason.

## Setup

```bash
# Python 3.12+ and uv (https://docs.astral.sh/uv/)
uv sync --all-packages      # one virtualenv for the core and every package in packages/
```

The workspace sets `link-mode = "copy"`, so it also works on synced folders
(OneDrive, Dropbox) and network shares.

### Database

Postgres 17 with pgvector runs in Docker for local work and tests:

```bash
docker compose up -d --wait            # 127.0.0.1:56432; BRAIN_PG_PORT changes it
export BRAIN_DATABASE_URL=postgresql+psycopg://brain:brain-local-only@127.0.0.1:56432/brain
uv run brain db upgrade                # apply migrations
uv run brain db current                # revision of the database and the latest one
```

The database tests create their own database (`brain_test_<random>`), migrate
it, and drop it at the end. They run when `BRAIN_TEST_DATABASE_URL` points to a
server where that user can create databases, and are skipped otherwise:

```bash
export BRAIN_TEST_DATABASE_URL=postgresql://brain:brain-local-only@127.0.0.1:56432/brain
```

The password in `compose.yaml` is for a container bound to localhost and
nothing else; never reuse it. Uploaded originals go to `BRAIN_BLOB_DIR`
(default `.brain-blobs/`, ignored by git).

### Migrations

Tables live in `src/company_brain/db/tables.py` (SQLAlchemy Core) and change
only through a migration in `src/company_brain/db/migrations/versions/`. Write
one by autogenerating against a database at the previous head, then read and
tidy it:

```bash
uv run python -c "from alembic import command; from company_brain.db import alembic_config; command.revision(alembic_config(), message='what changes', autogenerate=True, rev_id='0002')"
```

`test_migrations_match_the_tables` fails if the tables and the migrations
disagree. Migrations only add or change; one that drops data needs its own
pull request saying why.

## The gate

Run exactly what CI runs before pushing:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest                       # with BRAIN_TEST_DATABASE_URL set, as CI does
uv run brain packs check domain-packs
```

Never push red.

## What reviews look for

- **Packs are data, not code.** A domain pack selects and configures components by
  name; it never ships Python (decision D-04).
- **Parsers are separate distributions.** A new parser is a new package under
  `packages/` with its own `pyproject.toml`, `CHANGELOG.md`, entry point in the
  `company_brain.parsers` group and golden files. Its version follows the fixed
  semver meaning in [Parsers](docs/architecture.md#what-each-version-means): changing any `section_key` is a major bump and
  raises `section_scheme`. Its tests call `check_release`, which compares the
  goldens and version with the snapshot of the last release in `releases/`;
  the commit that releases a version records its snapshot with
  `RECORD_RELEASE=1 uv run pytest packages/<parser>`.
- **Constructor injection only.** Collaborators arrive through constructors and
  `Deps.provide`; only the composition root knows concrete implementations. No
  module-level clients, no global configuration reads.
- **Fail closed.** Unknown fields in packs are errors (`extra="forbid"`), unknown
  relations and types are errors, a parser outside the allowlist is never loaded.
- **Every relation declares its cardinality** (`single`, `multi` or `append`) and
  a description in the ontology; every class has a description. The extraction
  model reads them.
- **No secrets.** Not in code, tests, fixtures or docs. Reference secrets by name.

## Commits

[Conventional Commits](https://www.conventionalcommits.org/) for the subject
(`feat(sdk): ...`, `fix(packs): ...`). Scopes: `sdk`, `parser-<name>`, `packs`,
`parsers`, `cli`, `ci`, `docs`.

## Domain packs

A new vertical goes under `domain-packs/<name>/` and imports `core@1`. It must
ship at least `pack.yaml`, `ontology.yaml`, `extraction.md` and the evaluation
files of [Evaluation](docs/architecture.md#evaluation); `brain packs check`
tells you what is missing.

## Decisions

Significant decisions are recorded in the
[Decisions](docs/architecture.md#decisions) table with their reason and the
alternatives discarded. Superseding one means adding a new entry, not rewriting
the old one.
