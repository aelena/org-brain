# Changelog: brain-parser-docling

Versions follow the fixed meaning of the parser contract: a patch changes
nothing observable, a minor may change the Markdown but not the section keys,
a major changes the section keys and raises `section_scheme`. Upgrading Docling
counts: if the goldens change, so does the version.

## [1.0.0] - unreleased

`section_scheme` 1.

### Added

- DOCX, PPTX and HTML on `docling-slim`, without models or torch.
- PDF through Docling's layout and table models, behind the `pdf` extra; the
  factory refuses `pdf: true` when the extra is missing.
- One section per heading up to `max_heading_level` (default 3), keyed by the
  slugged heading path, as in `brain-parser-markdown`.
- `ocr: true` is refused for now.
