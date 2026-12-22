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
- Folder sources (`type: folder`, `company_brain.connectors.folder`) and
  `brain sync [BRAIN [SOURCE]]`: scan a folder, queue new and changed files,
  remove those gone after a complete scan. Upload and folder share
  `company_brain.connectors.items`.
- `brain status [BRAIN] [--json]`: items (and those waiting for ingestion),
  episodes by state, chunks and jobs per brain, with the oldest queued job and
  the latest failures (`company_brain.status`).
- Postgres schema for phase 1 (`company_brain.db`): brains, sources, source
  items, episodes, chunks with a full-text `tsvector`, and a job queue; first
  Alembic migration; `brain db upgrade` and `brain db current`;
  `compose.yaml` with Postgres 17 and pgvector; database tests against a
  throwaway database, run in CI with a Postgres service.
- Brains and sources as configuration (`company_brain.config`): one YAML per
  brain under `config/brains/`, `brain config check` (in CI) and
  `brain config apply` (dry run by default, `--apply` writes in one
  transaction, never deletes, refuses to move a source or change its type);
  an example brain `br_sales_demo`.
- Episode builder (`company_brain.ingest.episodes`): deterministic ids, keep,
  supersede, remove, full replacement on a new section scheme, duplicates
  across documents (skipped, and promoted when their original is retired),
  undoing an edit reuses the old episode. Migration 0002 adds the state of
  each derived index to episodes.
- Chunker (`company_brain.ingest.chunks`): blocks packed up to a size, code
  fences and paragraphs kept whole, full-text vector in the brain's language
  with the heading path weighted higher; pending episodes taken with
  `SKIP LOCKED`.
- Ingestion end to end: upload connector (`company_brain.connectors.upload`),
  local content-addressed blob store, job queue in Postgres (one queued job per
  document, `SKIP LOCKED`, retries with backoff, stale jobs requeued) and the
  worker (`company_brain.ingest.worker`), with `brain upload add|remove` and
  `brain worker`. Migration 0003 lets a job queue while another runs for the
  same document.
- `notes` example pack (Markdown and office documents with the parsers that
  exist) and example brain `br_notes_demo`, used by the quick start.
- Evaluation set of the sales vertical: 44 questions over a synthetic corpus of
  26 documents (`domain-packs/sales/eval/`), replacing the format sample.
  `company_brain.evals` (model, checks against the corpus, runner),
  `company_brain.retrieval.lexical` (full-text search, any word of the query)
  and `brain eval check` / `brain eval run`. CI checks the sets and prints the
  lexical baseline of the sales set.

### Changed

- The competitor of the sales samples is now the invented Grupo Revisa.

### Fixed

- `notes` pack 0.1.1: its Docling rules set `pdf: false`, so it compiles
  without Docling's `pdf` extra (0.1.0 only compiled where the extra was
  installed, which broke the quick start on a plain install).
- `brain-parser-docling` 1.0.0 in the allowlist; the `core` pack (1.1.0)
  accepts `docling >=1.0,<2`.
- CI job for PDFs with Docling's layout model (the `pdf` extra).
