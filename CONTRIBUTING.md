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

## The gate

Run exactly what CI runs before pushing:

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run pytest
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
