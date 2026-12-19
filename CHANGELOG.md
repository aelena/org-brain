# Changelog

All notable changes to the `company-brain` core are recorded here. Each package
under `packages/` keeps its own changelog. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `core` and `sales` example domain packs (LinkML ontologies, SKOS taxonomies,
  structural rules, evaluation samples).
- Domain pack model, loading with `imports`, static checks and compilation
  against installed parsers (`company_brain.packs`).
- Parser registry with an allowlist checked before loading
  (`company_brain.parsers`), `ParserSelector` and fallback by error, emptiness
  or thin output.
- `brain` CLI: `packs check`, `packs compile`, `parsers list`, `parsers schema`.
- Architecture document (`docs/architecture.md`).
- `brain-parser-docling` 1.0.0 in the allowlist; the `core` pack (1.1.0)
  accepts `docling >=1.0,<2`.
- CI job for PDFs with Docling's layout model (the `pdf` extra).
