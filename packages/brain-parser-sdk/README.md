# brain-parser-sdk

The contract every Company Brain parser implements (see docs/architecture.md, Parsers).

A parser is a separate Python distribution that exposes a `ParserSpec` through
an entry point in the `company_brain.parsers` group:

```toml
[project.entry-points."company_brain.parsers"]
markdown = "brain_parser_markdown:SPEC"
```

```python
from brain_parser_sdk import ParserSpec

SPEC = ParserSpec(name="markdown", section_scheme=1, needs=(), factory=make_parser)
```

- `RawItem` goes in, `ParsedDocument` (sections with stable `section_key`s and
  stats) comes out.
- `brain_parser_sdk.testing` holds the checks a parser runs in its own CI:
  `check_document`, `check_parser`, `assert_golden` and `check_version_bump`.
- `contract_schemas()` exports the JSON Schema of the input and output, so a
  parser can run out of process or in another language.

The major version of this package is the contract version.
