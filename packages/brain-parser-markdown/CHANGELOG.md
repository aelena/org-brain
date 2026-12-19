# Changelog: brain-parser-markdown

Versions follow the fixed meaning of the parser contract: a patch changes
nothing observable, a minor may change the Markdown but not the section keys,
a major changes the section keys and raises `section_scheme`.

## [1.0.0] - unreleased

`section_scheme` 1.

### Added

- `text/markdown` and `text/plain`. One section per ATX heading up to
  `max_heading_level` (default 3); headings inside fenced code are ignored.
- Section keys are the slugged heading path (`setup/linux`), with `-2`, `-3`...
  for repeated paths, and `_preamble` for text before the first heading.
