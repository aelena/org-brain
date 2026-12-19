# brain-parser-markdown

Reference parser for Company Brain: Markdown and plain text, no heavy
dependencies. It is also the worked example of a parser distribution: entry
point, `ParserSpec`, contract checks and golden files.

| Option | Default | Meaning |
|---|---|---|
| `max_heading_level` | `3` | Deeper headings stay inside their parent's section |

`section_scheme` 1: the key of a section is the path of its headings, each
slugged (lowercase ASCII, `-` between words) and joined with `/`. A repeated
path gets `-2`, `-3`... in order of appearance. Text before the first heading is
`_preamble`; a plain-text file is a single `body` section.

Golden files live in `tests/golden/`. Regenerate them deliberately with
`UPDATE_GOLDENS=1 uv run pytest packages/brain-parser-markdown`, and bump the
version as the changelog says. `releases/` keeps what each released version
produced; the tests reject a version that does not match what changed since the
last one. Releasing a version records its snapshot:
`RECORD_RELEASE=1 uv run pytest packages/brain-parser-markdown`.
