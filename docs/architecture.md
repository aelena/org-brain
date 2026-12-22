# Architecture

This is the public design of Company Brain. Sections marked **(built)** have
code in this repository; the rest is the plan the code follows, phase by phase
(see [Roadmap](#roadmap)). Decisions and their reasons are in
[Decisions](#decisions). Diagrams of every view are in
[diagrams.md](diagrams.md).

## Goal

Connect an organisation's sources (documents, mail, chats, repositories,
tickets, CRM), turn them into knowledge that can be queried with citations and
with temporal history, and answer questions through an agent.

Changing **vertical** (sales, insurance, technology, operations) means changing
a **domain pack**: ontology, taxonomies, extraction instructions, parser
selection and options, retrieval profile and evaluation. It never means
touching the core. If a new kind of source needs a parser, a parser package is
published (see [Parsers](#parsers)) and the domain pack references it by name
and version range.

Out of scope for v1: images inside documents, writing back to sources, formal
OWL reasoning, code inside domain packs, out-of-process parsers.

## Principles

1. **Configuration is code.** Ontologies, taxonomies, agents, prompts,
   admin-declared sources, parser selection and limits live in versioned files,
   are validated in CI and applied on deploy. The database holds data, never
   the definition of the system.
2. **Schemas change through migrations**, ordered and reviewable.
3. **Episodes are the truth; everything else is derived.** The sectioned text
   of each source is the primary record. Chunks, the lexical index and the
   graph are derived indexes that can be rebuilt from the episodes. A graph
   fact never outlives the text it came from.
4. **What a source knows for certain is written by code**, not by a model
   (author, date, sender, repository, folder).
5. **Nothing is merged or deleted from knowledge without a trace**; entity
   merges are confirmed by a person and can be undone.
6. **No evaluation, no change.** A new ontology, model, parser or retrieval
   setting is activated only if the evaluation does not get worse.
7. **Few pieces of infrastructure.** Each added system must justify what it
   brings against what it costs to run.
8. **Every external provider sits behind an interface of our own** (models,
   graph, rerank, parsers).
9. **One place where things are wired.** Dependencies are passed through
   constructors; only the composition root knows concrete implementations.
10. **Domain packs are data, not code.** They choose and configure pieces by
    name; they do not implement them.
11. **Parsers are software with their own lifecycle**: versioned, tested,
    published and retired independently of the core, against a stable contract.

## Overview

More views (C4 context, containers and components, the logical model and
sequence diagrams of each flow) are in [diagrams.md](diagrams.md).

```mermaid
flowchart LR
  subgraph Sources
    SP[SharePoint / OneDrive]
    OL[Outlook]
    TM[Teams]
    GH[GitHub / Azure DevOps]
    CRM[CRM]
    UP[Manual upload]
    FD[Folder]
  end

  subgraph Parsers[Published parser packages]
    PM[brain-parser-markdown]
    PD[brain-parser-docling]
    PX[...]
  end

  subgraph Ingestion
    CN[Connectors] --> SEL[ParserSelector]
    SEL --> PA[Selected parser]
    PA --> EP[Episodes]
    EP --> CH[Chunks + context + embeddings]
    EP --> EX[Graph extraction]
    EP --> ST[Structural facts]
  end

  subgraph Store
    PG[(Postgres: episodes, chunks,\npgvector, FTS, ACL, jobs)]
    GR[(Temporal graph)]
    BL[(Blob: original files)]
  end

  subgraph Answering
    RT[Hybrid retrieval] --> RR[Rerank]
    RR --> AG[Agent]
  end

  DP[[Domain pack:\nLinkML + SKOS + prompts +\nparser rules + profile + eval]]
  REG[(Parser registry:\nallowed entry points)]

  Parsers -. installed from the lockfile .-> REG
  Sources --> CN
  CH --> PG
  EP --> PG
  PA --> BL
  EX --> GR
  ST --> GR
  DP -. selects and configures .-> SEL
  REG -. specs .-> SEL
  DP -. guides .-> EX
  DP -. guides .-> RT
  PG --> RT
  GR --> RT
  AG --> API[API / chat]
```

| Component | Responsibility |
|---|---|
| API | Person authentication (SSO), chat, administration of brains and sources. No business logic in routers. |
| Connectors | One per source type. List changes, download, return the item with its metadata and ACL. Part of the core. |
| Parser SDK **(built)** | The common contract and its CI checks. Its own versioned package. |
| Parser packages **(built: markdown, docling)** | One distribution per parser, with its own version and releases. |
| Parser registry **(built)** | Discovers installed, allowed parsers at start-up. |
| ParserSelector **(built)** | Compiled per domain pack; picks the parser for each item. |
| Ingestion pipeline | Episodes, chunks, extraction and structural facts as idempotent jobs. |
| Store | Postgres as the primary record; the graph as a derived index; Blob for originals. |
| Retrieval | Configurable hybrid pipeline with a per-pack profile. |
| Agent | A few well-defined tools over retrieval. |
| Domain packs **(built: model, loading, checks, compilation)** | Ontology, taxonomies, parser rules, profile and evaluation per vertical. |
| Evaluation | Question sets and annotated extraction per vertical, in CI. |

## Data model

| Table | Key content |
|---|---|
| `brains` | id, name, domain pack and pinned version, access mode |
| `sources` | id, brain, type, target, owner, delegated connection, filters, state |
| `source_items` | a document of a source: id at the origin, name, url, etag, last modified, origin ACL |
| `episodes` | one section of a document |
| `chunks` | a piece of an episode: text, context sentence, `vector(n)`, `tsvector`, brain, inherited ACL |
| `concepts` | a brain's own SKOS concepts: preferred and alternative labels, rejected labels, scheme |
| `entity_merges` | each confirmed entity merge, with what is needed to undo it |
| `principals`, `memberships` | users, groups and memberships |
| `connections` | each person's delegated (OAuth) accounts, encrypted token |
| `jobs` | ingestion queue and trace |
| `activity` | who changed which brain by hand |

**Episode.** Deterministic id: a hash of the document, the parser name, its
`section_scheme`, the `section_key` and the content hash, so a section whose
text changes becomes a new episode, and the same text from the same parser
always gets the same id (the parser version stays out: a patch with identical
output reprocesses nothing). Also text, heading path, position,
`occurred_at` and `time_source`; state `active`, `superseded` or `removed`;
`duplicate_of`; and the state of each derived index (`chunks_status`,
`graph_status`: `pending`, `done` or `skipped`), so a retry resumes where it
stopped. It records the
**parser** (`parser_name`, `parser_version`, `section_scheme`) and the
**extraction provenance** (engine and version, model, prompt hash, pack and
version, time). Provenance lives on the episode because every fact of an
episode comes from the same extraction call.

**Temporal graph.** Bitemporal whatever the engine: an entity has a type (an
ontology class), a name, a summary and optionally a taxonomy concept; a fact
has subject, predicate, object, text, `valid_from`/`valid_to` (when it is true
in the world), `time_source` and confidence, `recorded_at`/`retracted_at` (when
the system knew it), the episodes it comes from, and its origin (`extracted`
or `structural`). How a new fact closes older ones depends on the relation's
cardinality:

| Cardinality | A new fact with the same subject and relation |
|---|---|
| `single` | closes (`valid_to`) the previous one |
| `multi` | lives alongside the others; each closes only if something explicitly contradicts it |
| `append` | is added; never closes and is never closed |

A fact is never deleted for being contradicted; it disappears only when every
episode it comes from disappears.

The tables of phase 1 (`brains`, `sources`, `source_items`, `episodes`,
`chunks`, `jobs`) are built: `src/company_brain/db/tables.py`, created by the
migrations in `src/company_brain/db/migrations/`. Chunks have no vector column
yet; it arrives with the embedding provider.

## Brains and sources as configuration **(built)**

Brains and their sources are files in the configuration repository (D-18), one
per brain, `config/brains/<brain id>.yaml`:

```yaml
id: br_sales_demo
name: Sales demo
pack: sales@0.3.0          # an exact version: a brain never moves pack by itself
language: spanish          # PostgreSQL text search configuration for its chunks
access:
  mode: open               # or members, with principals: [group:sales, user:ana]
sources:
  - id: src_sales_demo_upload
    name: Uploads
    type: upload           # only types with a connector are accepted
    filters:
      extensions: [".docx", ".md", ".pdf", ".pptx"]
      max_file_size_mb: 25
```

- `brain config check` validates every file (unknown fields, id patterns, the
  pack resolving at that version, a source id used once across brains) and
  reports every problem at once. CI runs it.
- `brain config apply` compares the files with the database and prints the
  plan: what it would create, update, and what is in the database but not in
  the files. It writes only with `--apply`, in one transaction, under an
  advisory lock so two deploys cannot interleave.
- **Applying never deletes.** A brain or source missing from the files is
  reported and left alone; retiring one is `state: archived` (brain) or
  `state: disabled` (source), which stops ingestion and keeps what was
  ingested.
- **Identifiers never change**, and neither do a source's brain or type: the
  plan refuses them. A different place to read is a new source.
- Secrets never go in these files; a connector that needs credentials names
  them, and the deployment provides them.

## Domain packs

**(built)** `company_brain.packs`: model, loader with inheritance, ontology and
taxonomy loading, structural rules, static checks and compilation.

```
domain-packs/
  core/                       # shared by every vertical
    pack.yaml
    ontology.yaml             # LinkML, cardinality on every relation
    taxonomies/*.ttl          # SKOS
    extraction.md             # instructions for the extractor
    structural.yaml           # fixed rules per source type
    eval/
      questions.yaml
      probe.yaml              # relational and temporal questions
      extraction/*.yaml       # annotated texts
  sales/
    pack.yaml                 # imports: [core@1]
    ...
```

### `pack.yaml`

Loaded into a Pydantic model where unknown fields are errors
(`company_brain/packs/model.py`). Fields: `name`, `version` (semver),
`imports` (`name@major`), `requires_parsers` (name → version range),
`ontology`, `taxonomies`, `extraction_prompt`, `structural`, `parsers` (rules),
`relations` (retrieval tuning per relation), `retrieval` (profile) and `eval`
(files, maximum regression and floors).

A parser rule:

```yaml
parsers:
  - match: {mime_type: application/pdf}   # fields of the item or its metadata
    use: docling
    options: {ocr: false}                 # kwargs of the parser's factory
    fallback: azure_doc_intel
    fallback_options: {model: prebuilt-layout}
    fallback_when: {on_error: true, empty: true, min_chars_per_page: 200}
```

The rule with most `match` keys wins; on a tie, the first one. The fallback
runs when the main parser raises, produces no text, or produces fewer
characters per page than `min_chars_per_page` (a scanned PDF without OCR).

**Cardinality is not in `pack.yaml`.** It lives only in the ontology: changing
it forces re-extraction, so it is a major ontology change, never a tweak.

### Inheritance

What a pack declares replaces what it inherits, key by key: `parsers` merge by
`match` (own rules first), `requires_parsers` merge by name with ranges
intersected, `relations` by name, `retrieval` field by field. Taxonomies,
extraction instructions and structural rules accumulate, imported first. If no
installed version of a parser satisfies every range in the chain, the pack
does not compile.

### Ontology (LinkML)

- A slot whose range is a class is a **relation** and declares
  `annotations.cardinality`.
- A slot whose range is a type or enum is an **attribute**. Declare one only if
  something reads it: graph engines that extract attributes pay a model call per
  entity per typed class.
- Every class and relation has a description: the extraction model reads them.
- `annotations.skos_scheme` binds a class to a taxonomy scheme; its instances
  are concepts of that scheme.

LinkML generates Pydantic models, JSON Schema and Mermaid diagrams from the same
source; each pack keeps them in `generated/`.

### Taxonomies (SKOS)

Synonyms (`altLabel`) normalise entities and expand queries, across languages;
hierarchy (`broader`/`narrower`) lets a question about "maintenance" include
its kinds; mappings (`exactMatch`, `closeMatch`) relate verticals. Labels are
matched without accents or case. Each brain may add its own concepts (clients,
people) in the database.

### Structural facts: `structural.yaml`

What a source knows for certain is written by rules, without a model
(`company_brain/packs/structural.py`):

```yaml
rules:
  - source_type: crm_record             # which items it applies to
    when: {is_won: false}               # optional: equality on metadata
    subject: {type: Oportunidad, name: "{name}"}
    facts:
      - relation: en_etapa
        object: {type: Etapa, concept_from: "{stage}"}
      - relation: interesada_en
        each: products                  # one fact per element of the list
        as: product                     # the element's name in templates
        object: {type: Producto, concept_from: "{product}"}
      - relation: participa_en
        reverse: true                   # the object is the relation's subject
        object: {type: Persona, name: "{organizer}"}
    attributes: {importe: "{amount}"}   # attributes of the subject
    valid_from: "{stage_changed_at}"    # if missing, the item's date
```

- **Templates**: `{field}` and `{a.b}` read the item's metadata;
  `{item.name}`, `{item.source_type}` and `{item.mime_type}` read the item;
  inside an `each`, the `as` variable.
- **Nodes** have a `type` and exactly one of `name` (a template) or
  `concept_from` (a template resolved against the class's SKOS scheme by
  preferred label, alternative label or notation; only for classes with a
  `skos_scheme`). The node takes the concept's official name.
- **Applying**: a rule whose subject cannot be rendered writes nothing; a fact
  or attribute with a missing field, an unknown concept or a value outside its
  enum is **skipped and reported**, never guessed. An unknown concept is
  proposed, never created.
- **Checks** at compile time: classes exist and are not abstract; relations
  exist; subject and object (swapped by `reverse`) fit the relation's domain
  and range, inheritance included; attributes exist on the subject's class;
  `concept_from` only on classes with a scheme; templates are well formed.

### Versioning

Semver; a brain pins `pack@version`. **Minor**: descriptions, synonyms, parser
rules towards a parser with the same `section_scheme`, retrieval weights.
**Major**: classes or relations removed or renamed, a cardinality change, a
parser rule towards another parser or another major version (new
`section_scheme`). A major forces reprocessing or re-extraction, at a cost. No
version is activated without passing its evaluation.

## Parsers

### Why they are separate distributions

They change at another pace (a parser improves when a hard document shows up);
their dependencies are heavy and different (Docling pulls layout models and
PyTorch, a CRM parser only an HTTP client); a vertical may need a parser that
another does not, written by another team; and a parser is easy to test in
isolation: a file goes in, Markdown comes out.

### Contract: `brain-parser-sdk` **(built)**

Its major version **is** the contract version: a parser built against
`brain-parser-sdk 1.x` works with any core that speaks contract 1.

- `RawItem` (source type, MIME type, name, bytes, metadata) goes in.
- `ParsedDocument` comes out: `ParsedSection`s, each with a `section_key`
  stable within its `section_scheme` and unique in the document, heading path,
  Markdown, date and `time_source`; plus `ParseStats` (pages, characters).
- `Parser` is a protocol with `supports(item)` and `async parse(item)`.
- `ParserSpec` is what a package exports: `name`, `contract`,
  `section_scheme`, `needs` (collaborators such as `http` or `blob`) and
  `factory`. The parser's version is its distribution's, read from installed
  metadata.
- `brain_parser_sdk.testing`: `check_document`, `check_parser`,
  `assert_golden`, `check_version_bump` and `check_release`.
- `contract_schemas()`: JSON Schema of input and output, so a parser can run
  out of process or in another language.

### One package per parser

```
packages/brain-parser-markdown/
  pyproject.toml          # version, dependencies, entry point
  CHANGELOG.md
  src/brain_parser_markdown/__init__.py    # SPEC
  tests/golden/
    onboarding.md
    onboarding.expected.md
    onboarding.section_keys.json
```

```toml
[project.entry-points."company_brain.parsers"]
markdown = "brain_parser_markdown:SPEC"
```

### What each version means

| Bump | What may change | Checked in the parser's CI |
|---|---|---|
| Patch | Nothing observable: same Markdown, same section keys | goldens identical |
| Minor | The Markdown, with the same section keys; new options with defaults | section keys identical |
| Major | Section keys (and then `section_scheme` goes up), options removed or renamed, or the contract | `section_scheme` raised if keys changed; changelog entry |

Changing section keys without a major and a new `section_scheme` fails the
parser's CI. Each parser keeps, in `releases/<version>.json`, what every
released version produced on its goldens; its tests run `check_release`, which
applies the rule above between that snapshot and the current goldens and
version, so no package index is needed to compare against the last release.
The commit that releases a version records its snapshot (`RECORD_RELEASE=1`).
Upgrading a dependency counts: a new Docling that changes the goldens is a new
version of `brain-parser-docling`.

### Heavy dependencies as extras

`brain-parser-docling` reads DOCX, PPTX and HTML on `docling-slim`, without
models or torch. PDF needs Docling's layout and table models, so it sits
behind the `pdf` extra. The factory refuses `pdf: true` without the extra, so
the failure shows when a pack compiles, not on the first PDF. The workspace
resolves torch from PyTorch's CPU index (PyPI's Linux build pulls in CUDA),
and CI runs the PDF goldens in a separate job that caches the model weights.

### Lifecycle

1. Develop in the parser package, with its goldens.
2. Parser CI: SDK contract checks, goldens, version-bump check.
3. Publish to the package index.
4. Adopt: a pull request in the core bumps the lockfile; core CI installs,
   compiles every domain pack against the new version and runs the affected
   evaluations.
5. Deploy, then reprocess (below).
6. Roll back by reverting the lockfile; episodes record `parser_version`, so
   what the withdrawn version processed can be listed.
7. Retire: a version with a serious bug is yanked; core CI rejects a lockfile
   that contains it.

### One version per deployment

Python installs one version of each distribution per environment, so a
deployment runs one version of each parser, the lockfile's. If two domain packs
ask for ranges that do not overlap, core CI fails. If the conflict is real and
lasting, the way out is running that parser out of process behind the same
JSON contract (not built in v1).

### Registry, selection and compilation **(built)**

- `discover_parsers(allowed)` reads the `company_brain.parsers` entry points
  and **checks the allowlist (`config/parsers/allowed.yaml`) before loading**,
  because loading an entry point runs its code. A wrong contract or a parser
  name provided twice is an error.
- `compile_pack(resolved, installed, deps)` runs every static check, checks each
  required parser is installed within range, builds each rule's parser with
  `factory(**options, **deps.provide(spec.needs))`, and fails with every
  problem at once. An option a factory does not accept is a compilation error,
  not an ingestion error.
- `ParserSelector.select(item)` and `parse_with_fallback(rule, item)` pick and
  run the parser; the outcome records which parser and version produced the
  document, and why a fallback ran.
- `PackCache` compiles each `pack@version` once, on first use, so a brain
  created at run time works without a restart.

### Reprocessing after a parser upgrade

A document is always parsed whole by one version, so schemes never mix inside a
document. **Patch**: nothing to do. **Minor**: new or changed documents use the
new version; an optional job per brain reprocesses the rest (sections whose
hash changes are superseded and re-extracted). **Major** (new `section_scheme`):
reprocessing a document retires all its episodes and creates new ones; before
launching it, a dry-run report per brain gives the number of documents and
episodes and the estimated re-extraction cost, and a person approves it.
Sections are never matched by similarity across schemes: keeping facts from
text that no longer exists breaks principle 3.

## Dependency injection

Constructor injection with `Protocol` contracts and one composition root,
without a container. `Deps` holds shared collaborators (model client, HTTP,
blob, secrets) and gives each parser only what its spec `needs`. FastAPI's
`Depends` stays in the HTTP layer.

## Ingestion

One idempotent, retryable job per document: download (connector, with ACL);
parse (`select` + `parse_with_fallback`); episodes; chunks with a
context sentence (cheap model, cached by hash), lexical and vector indexes;
structural facts; graph extraction with the pack's ontology, the previous
section as context and the synonyms of the concepts the episode names; then
cardinality reconciliation. Never two extractions of the same brain at once.

### Episodes **(built)**

`company_brain.ingest.episodes`: `plan_episodes` decides, without touching the
database, what happens to each section a parser produced, compared with the
document's active episodes; `apply_episodes` writes the plan in the caller's
transaction with the document's row locked.

| The section | Becomes |
|---|---|
| same `section_key`, same text | kept (its position is refreshed if it moved) |
| same key, different text | a new episode; the old one is `superseded` |
| a key that is gone (a renamed heading too) | `removed` |
| any, after a new `section_scheme` | every old episode removed, every new one created |
| text already active in another document of the brain | created with `duplicate_of`, indexes `skipped` |
| text that comes back after an edit is undone | the old episode, active again |

Retired episodes keep their row and lose their chunks. When the original of a
duplicate is retired, its oldest duplicate takes its place and gets indexed,
so a text shared by two documents does not leave the brain with the first one.

### Uploads, the queue and the worker **(built)**

- **Upload** (`company_brain.connectors.upload`): into a source of
  `type: upload`, checked against the source's filters (extension, size) and
  state. The file name is the document's identity within its source: the same
  name replaces it, `remove` takes it out. Identical bytes, once ingested,
  change nothing; before that, uploading them again retries a failed
  ingestion.
- **Folder** (`company_brain.connectors.folder`, decision D-23): a source of
  `type: folder` reads every file under `target.path` (`~` and environment
  variables expand; `recursive`, default true; `exclude`, globs on the path
  inside the folder). `brain sync` scans it: a file is read only when its
  modification time or size changed (kept as the item's `etag`) and queued
  only when its bytes did. The path inside the folder is the document's
  identity, so a moved file is a new document. Files gone, or no longer
  accepted by the filters, are removed, but only after a complete scan: a
  missing folder or an unreadable directory removes nothing. Hidden files and
  Office lock files are skipped; symbolic links to directories are not
  followed. Any folder works, including one that OneDrive or SharePoint keeps
  synchronised: the core does not depend on a particular document store.
- **Blobs** (`company_brain.blobs`): the original is stored content-addressed
  (`<brain>/<source>/<sha256><ext>`) in a local folder, behind a `BlobStore`
  protocol that an object store will implement.
- **Queue** (`company_brain.jobs`): jobs in Postgres, taken with
  `FOR UPDATE SKIP LOCKED`. At most one *queued* job per document; one may run
  meanwhile, so a change that arrives during processing is never lost. Failures
  retry with exponential backoff up to `max_attempts`; a job left running by a
  dead worker is requeued; a job that would requeue next to a newer one for the
  same document closes instead.
- **Worker** (`company_brain.ingest.worker`): one job kind, `ingest_item`,
  which brings a document up to date with what its row says *when the job
  runs*: an active document is read from the blob store (its hash checked),
  parsed with its brain's pack (`PackCache`, `select`, `parse_with_fallback`),
  turned into episodes and chunked; a removed one has its episodes retired.
  Parsing runs outside any transaction; before writing, the row is locked and
  its hash compared, and a document that changed meanwhile is left to the
  newer job (`stale`). No parser for a file, or a pack that does not compile,
  fails at once without retries.

### Chunks **(built, without context or vectors)**

`company_brain.ingest.chunks`: `split_chunks` cuts an episode into blocks
(paragraphs, lists, tables, fenced code), never cutting a block that fits, and
packs them up to 1,800 characters (about 450 tokens; characters stand in for
tokens until the provider and its tokenizer are chosen). A block too big alone
is cut by sentences, then at a space; a small tail joins the previous chunk.
`build_chunks` indexes the active, non-duplicate episodes whose
`chunks_status` is `pending`, taking them with `FOR UPDATE SKIP LOCKED` so two
workers never collide, and marks them `done`; rebuilding replaces an episode's
chunks. The full-text vector uses the brain's `language`, with the heading
path weighted above the text. The context sentence and the embedding arrive
with the model provider.

## Graph and extraction

Behind a `GraphStore` protocol (add and remove episodes, write structural
facts, reconcile, search facts, neighbours, entity timeline, merge and undo).
Option A to start: Graphiti on Neo4j. Option B: our own extractor and
bitemporal tables in Postgres (or Apache AGE). Phase 3 decides with data.

With Graphiti, its own model decides what to invalidate without knowing the
cardinality, so after each episode a `reconcile` step reopens facts of `multi`
and `append` relations that it closed, and closes the previous `single` fact if
it did not. That is a patch; its report is logged and the probe measures how
many closures it corrects. With option B, the code decides closures by design.

Graph queries are fixed and parameterised and always filtered by brain; never
text-to-Cypher or model-written SQL. A brain's graph can be rebuilt from its
episodes. Embeddings never leave through the API.

## Entity resolution

Proposals come from rules, not a model: same spelling without accents, first
name or initials of a longer name, a person's email, a company with and without
its legal form, taxonomy `altLabel`s. A person confirms each proposal; yes and
no can both be undone, and a no is remembered. Entities of classes with a
`skos_scheme` are always bound to a concept; one that matches none is proposed
as a new concept, never created silently.

## Retrieval and agent

Lexical (FTS) and vector search in parallel over chunks, filtered by brain and
ACL, fused with weighted Reciprocal Rank Fusion; graph facts (current or
`as_of` a date); neighbour expansion (`graph_hops`, 0 to 3); taxonomy expansion;
joint rerank of facts and chunks with minimums of each and a recency weight;
results with citations. Each step is switched and limited per brain, with the
pack's profile as default.

Agent tools: `search` (the whole pipeline), `explore_entity`, `timeline`,
`what_changed`, `read_document`. A tool never raises into the chat; permission
is checked on every call; answers always cite and may say "I don't know". For
relational or multi-hop questions the agent may decompose and retrieve once
more.

## Evaluation

In CI and before activating any change of pack, model, parser or retrieval.
Sets per vertical: general (30–50 questions with expected answer, documents
that must be cited and type), graph probe (at least 100 relational and temporal
questions), negatives (the answer does not exist, or the asker may not see it),
temporal traps, changes since a date, languages (including cross-language),
annotated extraction, and parser goldens. Metrics: accuracy (rubric-based LLM
judge, hand-checked on a sample), source recall, faithfulness, correct "don't
know", extraction precision and recall, correct closures, cost and latency. A
change passes if it does not regress more than `max_regression` against the
active version and stays above the `floors`.

### The general set of the sales vertical **(built)**

`domain-packs/sales/eval/`: 44 questions of every type above over a
**synthetic corpus** of 26 documents (a fictional maintenance company: CRM
records, meetings, offers in two versions, a contract, emails, catalogue, two
price lists, competitor notes and a margins file only management may read),
mostly in Spanish, two in English (D-22). `brain eval check` checks that every
cited document exists and that file names are unique (an upload is identified
by its name); `brain eval run PACK` ingests the corpus through the ordinary
path into its own brain, `br_eval_<pack>`, and measures source recall at `k`
documents, whether every cited document is found, and MRR, with the lexical
search of `company_brain.retrieval.lexical` (any word of the question, ranked
with `ts_rank`, headings weighted). Questions that expect "I don't know" and
permission questions are listed as not scored until there is an agent and
document permissions. CI prints the result in the job summary; nothing gates
on it yet.

First lexical baseline (15 December corpus, `k` = 5): recall 0.94, all cited
documents found in 0.89 of the 37 scored questions, MRR 0.79. The misses are
the aggregate and "what changed since" questions, which need several
documents or dates. Read the number with care: the questions name the
accounts and people the documents name, which favours lexical search, and
cross-language questions are found through those names (MRR 0.48). The margins
file reaches the top five for a question about the ACME offer: the leak the
permission questions are there to catch.

## Permissions

Brains are `open`, `members` (users and groups) or `personal`; being admin does
not grant use; contributing to a brain is a separate permission. Documents keep
the origin's ACL when the connector knows it; chunks and episodes inherit it and
retrieval filters by it. Graph facts are visible if at least one of their
episodes is; the leak through entity summaries is handled by generating
summaries at query time from visible facts, partitioning the graph, or keeping
restricted documents in separate brains (open decision). Delegated connectors
read with the person's own account.

## Roadmap

| Phase | Delivers | Exit criterion | State |
|---|---|---|---|
| 0 | Repo, CI; domain pack format and validation; parser SDK and a first parser package; discovery and allowlist; `core` pack | an invalid pack, or one that requires a missing or out-of-range parser, breaks CI; the parser CI rejects a section-key change without a major | **done**, except a package index (postponed, D-20) |
| 1 | Ingestion of 2 sources (upload + folder) into episodes and chunks; general evaluation set of the first vertical | idempotent ingestion tested; evaluation runnable | **in progress**: upload and folder connectors, queue, worker, episodes, chunks and the sales evaluation set with its lexical baseline built; SharePoint becomes an optional source type, built when a deployment needs it |
| 2 | Hybrid retrieval, chunk context, agent with citations | baseline measured | |
| 3 | Graph probe: ~50 documents extracted, ≥100 probe questions, compared with phase 2 | the graph beats the baseline by a margin fixed before measuring | |
| 4 | SKOS taxonomy in retrieval and normalisation | measured improvement | |
| 5 | Full graph with the pack's ontology, cardinality and reconciliation | better relational and temporal answers at acceptable cost | |
| 6 | Entity resolution with human confirmation | | |
| 7 | Per-document permissions and the policy for derived facts; delegated connectors | negative permission tests pass | |
| 8 | Second vertical, with at least one new parser released on its own cycle | switching vertical without touching the core | |

## Decisions

| ID | Decision | Reason | Discarded |
|---|---|---|---|
| D-01 | Episodes as the primary record; the rest are derived indexes | Rebuild graph, vectors and lexical index when ontology, model or parser change; the graph engine stays swappable | Graph as the truth; whole documents |
| D-02 | Postgres + pgvector at the core; graph behind `GraphStore` | Few pieces; transactions, ACL and jobs in one place | A dedicated vector database; schemaless stores without migrations |
| D-03 | Parsers share a contract and are selected by pack rules | Ingestion knows no implementation; switching parser is configuration | Parsers hard-wired by file type |
| D-04 | Domain packs contain no code | Keeps configuration reviewable; no unreviewed code runs | Packs with their own Python modules |
| D-05 | Constructor injection + `Protocol` + one composition root | Explicit and easy to test | A container from day one; `Depends` in business logic |
| D-07 | Cardinality per relation (`single`/`multi`/`append`) | Avoids closing valid facts | "A new fact always closes the previous one" |
| D-08 | A new `section_scheme` is handled by reprocessing, with a report and approval | Correct, no special code, cost visible upfront | Fuzzy matching of sections |
| D-09 | Graph probe after the hybrid baseline, with its own question set | Compare against something measured, with enough questions | Probing before a baseline exists |
| D-10 | Python for the whole system | Graphiti, Docling, LinkML and rdflib are Python | C# / .NET |
| D-11 | Fixed, parameterised graph queries | Safety and predictability | Text-to-Cypher |
| D-12 | Rule-based entity resolution with human confirmation and undo | A wrong merge pollutes knowledge | Automatic merging by a model |
| D-13 | Each parser is its own distribution with fixed-meaning semver, discovered through entry points | Independent lifecycle; heavy dependencies isolated; other teams can contribute | Parsers inside the core |
| D-14 | One version of each parser per deployment, pinned in the lockfile | What Python allows; conflicts surface in CI | Several versions in one process |
| D-15 | Extraction provenance on the episode | All facts of an episode come from one call | Provenance on every fact |
| D-16 | Cardinality only in the ontology | Changing it forces re-extraction; it must not be tweakable in passing | Overriding it from `pack.yaml` |
| D-17 | Allowlist of parser distributions, checked before loading | Loading an entry point runs code | Loading everything installed |
| D-18 | Brains and sources are defined in YAML in a config repository; `brain config apply` writes them to the database | Changes are reviewed in pull requests and environments are reproducible; the tables reflect the YAML | The database as source of truth, edited through an admin API |
| D-19 | One organisation per deployment in v1; everything scoped by `brain_id`, no `tenant_id` | Simpler schema and permissions; isolation between organisations comes from separate deployments | A `tenant_id` column or a schema per tenant |
| D-20 | The deliverable is a container image built from this monorepo and its lockfile; no package index yet | Deployments run the image; parsers are pinned by the lockfile | Publishing to PyPI now |
| D-21 | Data access with SQLAlchemy 2 Core (no ORM) over async psycopg 3; Alembic migrations autogenerated, then read and tidied by hand; a test fails when tables and migrations disagree | Explicit statements are easy to review and to make idempotent (`ON CONFLICT`, `SKIP LOCKED`); one driver for sync migrations and async code | An ORM with unit-of-work; raw SQL files without a schema model; asyncpg (a second driver for migrations) |
| D-22 | The evaluation corpus of the first vertical is synthetic, written for the questions and kept in the repository | The repository is public and no real sales corpus can be published; a corpus written with its questions can hold every trap the spec asks for | A real corpus kept outside the repository (not reproducible in CI, and it cannot be shared) |

Open: the final graph engine; how brains migrate across major pack versions;
permissions on derived facts; model and embedding provider; BM25 or Postgres
FTS; cloud; agent framework; when parsers go out of process; one repository per
parser or a monorepo; which package index (revisit when a parser is written
outside this repository, or a bad parser version must be withdrawn from
deployments we do not control; until then, `git+…@<tag>#subdirectory=` installs
a package from a tag).
