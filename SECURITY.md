# Security policy

## Reporting a vulnerability

Please do **not** open a public issue, discussion or pull request.

Use GitHub private vulnerability reporting (the **Security** tab, then **Report
a vulnerability**). Include the affected package and version (or commit), a
description, the impact and a reproduction if you have one. We acknowledge
within 5 working days and coordinate disclosure with you (default embargo 90
days).

## Supported versions

The project is pre-1.0. Only `main` receives fixes.

## Design commitments

These properties are built and tested to hold; a violation is a security bug.

- **Only allowed parser distributions are loaded.** The registry checks the
  allowlist *before* `EntryPoint.load()`, because loading an entry point runs
  its code (decision D-17).
- **Domain packs contain no code.** They are YAML, LinkML, Turtle and Markdown,
  validated with `extra="forbid"` models.
- **Graph queries are fixed and parameterised**, always filtered by brain. Model
  output is never turned into Cypher or SQL (decision D-11).
- **No secrets in git.** Configuration names secrets; it never contains them.
