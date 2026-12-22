# org-brain

<!-- badges-start -->
[![CI](https://img.shields.io/github/actions/workflow/status/aelena/org-brain/ci.yml?branch=main&style=flat&logo=githubactions&logoColor=white&label=CI)](https://github.com/aelena/org-brain/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.12%20%7C%203.13-3776AB?style=flat&logo=python&logoColor=white)](pyproject.toml)
[![Ruff](https://img.shields.io/badge/linter-ruff-D7FF64?style=flat&logo=ruff)](https://docs.astral.sh/ruff/)
[![mypy](https://img.shields.io/badge/types-mypy%20strict-2A6DB2?style=flat)](https://mypy-lang.org/)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue?style=flat)](LICENSE)
[![Status](https://img.shields.io/badge/status-pre--alpha-orange?style=flat)](docs/architecture.md#roadmap)
[![Contributor Covenant](https://img.shields.io/badge/Contributor%20Covenant-2.1-4baaaa?style=flat)](CODE_OF_CONDUCT.md)
<!-- badges-end -->

> A company brain whose vertical is a plug-in: LinkML ontologies, SKOS
> taxonomies and independently versioned parsers, behind evaluation gates.

**org-brain** (the Python distribution is `company-brain`) connects an
organisation's sources (documents, mail, chats, repositories, CRM), turns them
into episodes, chunks and a bitemporal knowledge graph, and answers questions
with citations through an agent.

What sets it apart is where the domain lives. Everything a vertical needs
(sales, insurance, tech, operations) ships as a **domain pack** of plain data:
an ontology in [LinkML](https://linkml.io/), taxonomies in
[SKOS](https://www.w3.org/2004/02/skos/), extraction instructions, rules that
write the facts a source already knows, parser selection, a retrieval profile
and an evaluation set. Parsers are **separate distributions** with their own
versions and release cycle, behind a stable contract. Changing vertical never
means touching the core.

> [!IMPORTANT]
> Pre-alpha. Phase 0 of the [roadmap](docs/architecture.md#roadmap) is mostly
> built: the domain pack format with its validation and compilation, the parser
> SDK, a reference parser and the parser registry. Ingestion, storage, retrieval
> and the agent are designed but not written yet. Nothing is published to PyPI.

## Contents

- [What works today](#what-works-today)
- [Concepts](#concepts)
- [Quick start](#quick-start)
- [A domain pack](#a-domain-pack)
- [A parser](#a-parser)
- [Repository layout](#repository-layout)
- [Development](#development)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [Security](#security)
- [License](#license)
- [Acknowledgements](#acknowledgements)

## What works today

| Piece | State |
|---|---|
| Domain pack model (`pack.yaml`), unknown fields rejected | built |
| Pack inheritance through `imports: [core@1]` | built |
| LinkML ontology loading: classes, attributes, relations with cardinality | built |
| SKOS taxonomies: labels and synonyms across languages, hierarchy | built |
| Structural rules (`structural.yaml`): validated against the ontology, applied to items | built |
| `brain-parser-sdk`: contract 1, contract checks, golden files, the semver rule | built |
| `brain-parser-markdown`: reference parser with golden files | built |
| `brain-parser-docling`: DOCX, PPTX and HTML without models; PDF with Docling's layout model behind an extra | built |
| Parser versions checked against the last released snapshot (`check_release`) | built |
| Parser registry with an allowlist checked before loading | built |
| `compile_pack`, `ParserSelector`, fallback on error, empty or thin output | built |
| `brain` CLI; CI with lint, types, tests, pack checks and secret scanning | built |
| Postgres schema (brains, sources, items, episodes, chunks, jobs) with Alembic migrations; `brain db upgrade` | built |
| Brains and sources in YAML: `brain config check` and `brain config apply` (dry run by default, never deletes) | built |
| Episode builder: keep, supersede, remove, duplicates across documents | built |
| Chunker with full-text index in the brain's language | built |
| Upload connector, local blob store, job queue in Postgres, worker: `brain upload`, `brain worker` | built |
| `brain status`: items, episodes, chunks and jobs per brain | built |
| Sales evaluation set (44 questions, synthetic corpus) and `brain eval check` / `brain eval run` with a lexical baseline | built |
| Folder connector: `brain sync` reads local, mounted or synchronised folders | built |
| SharePoint connector (optional source type) | later |
| Retrieval, agent, more connectors, temporal graph | designed |

## Concepts

- **Episode**: one section of a source document, with a deterministic id and a
  content hash. Episodes are the primary record; chunks, the lexical index and
  the graph are derived from them and can be rebuilt.
- **Domain pack**: the data that defines a vertical. Packs inherit from each
  other (`sales` imports `core@1`) and each brain pins one as `pack@version`.
- **Relation cardinality**: every relation in the ontology is `single` (a new
  fact closes the previous one), `multi` (facts coexist) or `append` (facts
  accumulate). It decides how the temporal graph closes facts.
- **Structural facts**: what a source knows for certain (a CRM record's
  account, stage and owner; a document's author) is written by rules, never
  guessed by a model.
- **Parser package**: a Python distribution that exposes a `ParserSpec`
  through the `company_brain.parsers` entry point. Its version has a fixed
  meaning: a changed section key is a major version and a new `section_scheme`.

The full design, with the reason for each decision, is in
[docs/architecture.md](docs/architecture.md). [docs/diagrams.md](docs/diagrams.md)
draws it: C4 context, container and component views, the logical model
(packages, data model, domain packs), sequence diagrams of the main flows and
an overall picture.

```mermaid
flowchart LR
  src[Sources] --> con[Connectors] --> sel[ParserSelector] --> par[Parsers]
  par --> epi[Episodes] --> chk[Chunks]
  epi --> gr[(Temporal graph)]
  chk --> pg[(Postgres + pgvector)]
  epi --> pg
  pack[[Domain pack]] -. selects and configures .-> sel
  pack -. guides .-> gr
  pg --> ret[Hybrid retrieval] --> agt[Agent with citations]
  gr --> ret
```

## Quick start

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/aelena/org-brain.git
cd org-brain
uv sync --all-packages
```

Check every domain pack. This is what CI runs, and it needs no parsers:

```console
$ uv run brain packs check
ok   core@1.1.0: 6 classes, 7 relations, 0 SKOS schemes, 0 triples
ok   notes@0.1.1: 6 classes, 7 relations, 0 SKOS schemes, 0 triples
ok   sales@0.3.0: 15 classes, 19 relations, 3 SKOS schemes, 119 triples
3 of 3 packs pass
```

See which parsers are installed and allowed:

```console
$ uv run brain parsers list
docling              brain-parser-docling 1.0.0  allowed
markdown             brain-parser-markdown 1.0.0  allowed
  docling: section_scheme 1, needs nothing
  markdown: section_scheme 1, needs nothing
```

Compile a pack against them. The example `sales` pack needs parsers that are
not written yet, and compilation says so:

```console
$ uv run brain packs compile sales
sales@0.3.0 does not compile
  - requires parser azure_doc_intel >=1.0,<2; none is installed and allowed
  - requires parser transcript >=1.0,<2; none is installed and allowed
  - requires parser crm_record >=1.0,<2; none is installed and allowed
```

Bring up Postgres (Docker), create the tables and load the example brains
from `config/brains/`. A plain `apply` only prints the plan; `--apply` writes
it:

```console
$ docker compose up -d --wait
$ export BRAIN_DATABASE_URL=postgresql+psycopg://brain:brain-local-only@127.0.0.1:56432/brain
$ uv run brain db upgrade
database at head
$ uv run brain config apply --apply
create        brain br_notes_demo
create          source src_notes_demo_upload
create          source src_notes_demo_folder
create        brain br_sales_demo
create          source src_sales_demo_upload
5 to create, 0 to update, 0 unchanged
```

Give a document to the notes brain and run the worker. The original goes to a
local folder (`BRAIN_BLOB_DIR`, by default `.brain-blobs/`), the job to the
queue in Postgres, and the worker parses it into episodes and chunks:

```console
$ uv run brain upload add br_notes_demo src_notes_demo_upload examples/proposal.md
queued         proposal.md (job 1)
$ uv run brain worker
done   job 1: item_id it_98b8..., action ingested, parser markdown 1.0.0, created 4, chunked 4
```

Change the price in the file and upload it again: only that section is
reprocessed, and the old one is superseded:

```console
$ uv run brain upload add br_notes_demo src_notes_demo_upload examples/proposal.md
queued         proposal.md (job 2)
$ uv run brain worker
done   job 2: item_id it_98b8..., action ingested, parser markdown 1.0.0, created 1, kept 3, superseded 1, chunked 1
```

`brain status` counts what each brain holds and what the queue is doing
(`--json` for scripts):

```console
$ uv run brain status br_notes_demo
br_notes_demo  Notes demo  notes@0.1.1  [active]
  sources   2
  items     1 active
  episodes  4 active, 1 superseded
  chunks    4
  jobs      2 done

jobs: 2 done
```

The notes brain also reads the `examples/` folder (a source of
`type: folder`). `brain sync` scans every folder source and queues what is
new or changed; files that disappear are removed after a complete scan. Run
it from a cron job or a scheduler as often as you like: unchanged files are
not even read. The folder holds the original proposal, so three of its four
sections are already in the brain from the upload and only the price gets
new chunks:

```console
$ uv run brain sync
br_notes_demo/src_notes_demo_folder: 1 queued, 0 unchanged, 0 removed, 0 skipped, 0 errors
  queued   proposal.md
$ uv run brain worker
done   job 3: item_id it_d856..., action ingested, parser markdown 1.0.0, created 4, duplicates 3, chunked 1
```

Any folder works: local, a network share, or one that OneDrive or SharePoint
keeps synchronised.

Uploading identical bytes again says `unchanged` and queues nothing;
`brain upload remove br_notes_demo src_notes_demo_upload proposal.md` takes the
document out. The `sales` brain cannot ingest yet: its pack needs parsers that
are not written.

Measure retrieval on the evaluation set of the sales vertical: 44 questions
over a synthetic corpus of 26 documents. Its corpus goes into a brain of its
own; until the parsers of the `sales` pack exist, the `notes` pack ingests it:

```console
$ uv run brain eval check
ok   sales: 44 questions (factual 12, relacional 7, temporal 5, agregada 5, negativa 4, permisos 3, trampa_temporal 2, cambios 2, idioma_cruzado 4), 26 documents
1 of 1 evaluation sets pass
$ uv run brain eval run sales --ingest-with notes
corpus: 26 queued, 0 unchanged, 0 removed; 26 jobs: chunked 80, created 80

lexical baseline of sales (corpus ingested with notes@0.1.1), first 5 documents

type             questions  scored  recall@5  found all    MRR
...
all                     44      37      0.94       0.89   0.79
```

Print the parser contract as JSON Schema, for a parser written in another
language or run out of process:

```bash
uv run brain parsers schema
```

Apply the structural rules of a pack to an item, from Python:

```python
from pathlib import Path

from brain_parser_sdk import RawItem
from company_brain.packs.check import check_pack
from company_brain.packs.loader import PackRepository
from company_brain.packs.structural import apply_structural

resolved = PackRepository(Path("domain-packs")).resolve("sales@0")
report = check_pack(resolved)

record = RawItem(
    source_type="crm_record",
    mime_type="application/json",
    name="opp.json",
    content=b"",
    metadata={
        "name": "ACME - Maintenance 2027",
        "account": "ACME",
        "stage": "Negotiation",
        "owner": "Ana Ruiz",
        "products": ["Preventive maintenance"],
        "stage_changed_at": "2026-11-12",
    },
)
result = apply_structural(resolved.structural, record, report.ontology, report.taxonomy)
for fact in result.facts:
    print(fact.subject.name, "|", fact.relation, "|", fact.object.name)
```

```text
ACME - Maintenance 2027 | de_cuenta | ACME
ACME - Maintenance 2027 | en_etapa | Negociación
ACME - Maintenance 2027 | propiedad_de | Ana Ruiz
ACME - Maintenance 2027 | interesada_en | Mantenimiento preventivo
```

"Negotiation" and "Preventive maintenance" are English synonyms in the SKOS
taxonomies, so the facts use the official concepts.

## A domain pack

```
domain-packs/sales/
  pack.yaml            # imports, required parsers, parser rules, retrieval profile, eval gates
  ontology.yaml        # LinkML: classes, attributes, relations with cardinality
  taxonomies/*.ttl     # SKOS: stages, products, sectors, with Spanish and English labels
  extraction.md        # instructions for the extraction model
  structural.yaml      # facts written by code from source metadata
  eval/                # questions, graph probe, annotated extraction
  generated/           # Mermaid, Pydantic and JSON Schema generated by LinkML
```

A relation in the ontology:

```yaml
en_etapa:
  description: Etapa en la que está ahora la oportunidad.
  domain: Oportunidad
  range: Etapa
  annotations:
    cardinality: single      # a new stage closes the previous one
```

A structural rule:

```yaml
rules:
  - source_type: crm_record
    subject: {type: Oportunidad, name: "{name}"}
    facts:
      - relation: en_etapa
        object: {type: Etapa, concept_from: "{stage}"}   # resolved against the SKOS scheme
      - relation: interesada_en
        each: products
        as: product
        object: {type: Producto, concept_from: "{product}"}
    valid_from: "{stage_changed_at}"
```

The example packs are written in Spanish, the language of their imagined
users; their labels carry English synonyms so that cross-language questions
resolve.

## A parser

```toml
# packages/brain-parser-markdown/pyproject.toml
[project.entry-points."company_brain.parsers"]
markdown = "brain_parser_markdown:SPEC"
```

```python
from brain_parser_sdk import ParserSpec

SPEC = ParserSpec(name="markdown", section_scheme=1, needs=(), factory=make_parser)
```

Its tests run the SDK's contract checks and compare the output with golden
files; `check_release` compares them with the snapshot of the last released
version and rejects a version that does not match what changed (section keys
changed without a major, Markdown changed in a patch).

PDF support in `brain-parser-docling` needs its `pdf` extra (torch on CPU and
Docling's layout model): `uv sync --all-packages --all-extras`. Without it,
DOCX, PPTX and HTML still work, and a pack that sends PDFs to `docling` does
not compile. A deployment loads only the distributions listed in
[`config/parsers/allowed.yaml`](config/parsers/allowed.yaml).

## Repository layout

```
src/company_brain/                core: packs, parser registry, CLI
packages/brain-parser-sdk/        the parser contract (its major version is the contract)
packages/brain-parser-markdown/   reference parser
packages/brain-parser-docling/    DOCX, PPTX, HTML and PDF on Docling
domain-packs/                     core and sales example packs
config/parsers/allowed.yaml       parser distributions this deployment may load
docs/architecture.md              design, roadmap and decisions
tests/                            core tests
```

## Development

```bash
uv sync --all-packages
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest --cov
uv run brain packs check
```

Regenerate a parser's golden files on purpose with
`UPDATE_GOLDENS=1 uv run pytest packages/<parser>`, then bump its version as
its changelog explains. Regenerate a pack's LinkML outputs with
`uvx --from linkml gen-erdiagram`, `gen-pydantic` and `gen-json-schema`.

## Roadmap

| Phase | Delivers |
|---|---|
| 0 | Repo, CI, domain pack format and validation, parser SDK and first parsers, registry and allowlist (**in progress**) |
| 1 | Ingestion of manual uploads and folders into episodes and chunks; general evaluation set |
| 2 | Hybrid retrieval (lexical + vector + RRF + rerank), chunk context, agent with citations: the measured baseline |
| 3 | Graph probe against that baseline, with at least 100 relational and temporal questions |
| 4–8 | Taxonomy in retrieval, full temporal graph, entity resolution, per-document permissions, a second vertical |

Details and exit criteria: [docs/architecture.md](docs/architecture.md#roadmap).

## Contributing

Contributions are welcome: read [CONTRIBUTING.md](CONTRIBUTING.md) first. This
project follows the [Contributor Covenant](CODE_OF_CONDUCT.md).

## Security

Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).
Never open a public issue for one.

## License

[Apache License 2.0](LICENSE). The example domain packs are under the same
license.

## Acknowledgements

Built on [LinkML](https://linkml.io/), [rdflib](https://rdflib.readthedocs.io/),
[Pydantic](https://docs.pydantic.dev/) and [packaging](https://packaging.pypa.io/).
Document parsing uses [Docling](https://github.com/docling-project/docling),
and the graph design draws on [Graphiti](https://github.com/getzep/graphiti).
