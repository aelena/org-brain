# Changelog: brain-parser-sdk

The major version of this package is the parser contract version (`CONTRACT`).
A parser built against `brain-parser-sdk 1.x` works with any core that speaks
contract 1.

## [1.0.0] - unreleased

### Added

- Contract 1: `RawItem`, `ParsedSection`, `ParseStats`, `ParsedDocument`,
  the `Parser` protocol and `ParserSpec`.
- `brain_parser_sdk.testing`: contract checks, golden files and the
  version-bump rule (a changed section key needs a major and a new scheme).
- `check_release` and `release_from_goldens`: the version-bump rule against
  the snapshot of the last released version kept next to each parser
  (`releases/<version>.json`, written with `RECORD_RELEASE=1`).
- `contract_schemas()`: JSON Schema of the contract for out-of-process parsers.
