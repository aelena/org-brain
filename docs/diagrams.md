# Architecture diagrams

Views of the design in [architecture.md](architecture.md), from the outside in:
system context, containers and components (C4 levels 1 to 3), the logical
model, and the main flows as sequences. Each element says whether it is
**built** or **planned**; the [roadmap](architecture.md#roadmap) says when the
planned parts arrive.

- [How to read the C4 views](#how-to-read-the-c4-views)
- [1. System context (C4 level 1)](#1-system-context-c4-level-1)
- [2. Containers (C4 level 2)](#2-containers-c4-level-2)
- [3. Components of the ingestion worker (C4 level 3)](#3-components-of-the-ingestion-worker-c4-level-3)
- [4. Components of the API (C4 level 3)](#4-components-of-the-api-c4-level-3)
- [5. Logical view: packages and their dependencies](#5-logical-view-packages-and-their-dependencies)
- [6. Logical view: data model](#6-logical-view-data-model)
- [7. Logical view: what a domain pack is made of](#7-logical-view-what-a-domain-pack-is-made-of)
- [8. Sequence: compiling a domain pack](#8-sequence-compiling-a-domain-pack)
- [9. Sequence: applying the configuration](#9-sequence-applying-the-configuration)
- [10. Sequence: ingesting one document](#10-sequence-ingesting-one-document)
- [11. Sequence: answering a question](#11-sequence-answering-a-question)
- [12. Sequence: releasing and adopting a parser version](#12-sequence-releasing-and-adopting-a-parser-version)
- [13. Overall architecture](#13-overall-architecture)

## How to read the C4 views

The C4 views (sections 1 to 4) use C4 notation on Mermaid flowcharts, whose
layout reads better than Mermaid's experimental C4 diagrams: dark blue for
people, blue for this system and its containers, light blue for components,
grey for external systems. A **dashed border** marks something planned, not
built yet. Each box says `[kind: technology]`.

## 1. System context (C4 level 1)

Who uses Company Brain and which systems it talks to. One deployment serves one
organisation (decision D-19).

```mermaid
flowchart TB
  employee["Employee<br/>[Person]<br/><i>Asks questions, uploads documents,<br/>connects their own mailbox or chats</i>"]:::person
  admin["Brain administrator<br/>[Person]<br/><i>Defines brains and sources,<br/>reviews entity merges</i>"]:::person
  author["Domain pack author<br/>[Person]<br/><i>Writes ontologies, taxonomies,<br/>rules and evaluation sets</i>"]:::person

  brain["<b>Company Brain</b><br/>[Software system]<br/><i>Turns an organisation's sources into episodes,<br/>chunks and a temporal graph; answers with citations</i>"]:::system

  configrepo["Config repository<br/>[Git repository]<br/><i>Domain packs, brains and sources in YAML,<br/>reviewed in pull requests</i>"]:::external
  m365["Microsoft 365<br/>[External system]<br/><i>SharePoint, OneDrive, Outlook, Teams;<br/>Entra ID for sign-in</i>"]:::external
  git["GitHub / Azure DevOps<br/>[External system]<br/><i>Repositories and commits</i>"]:::external
  crm["CRM<br/>[External system]<br/><i>Accounts, opportunities, quotes</i>"]:::external
  llm["Model provider<br/>[External system]<br/><i>Chat, extraction and embedding models</i>"]:::external

  employee -- "asks, uploads<br/>[HTTPS]" --> brain
  admin -- "edits brains and sources<br/>[pull requests]" --> configrepo
  author -- "edits domain packs<br/>[pull requests]" --> configrepo
  brain -- "reads at deploy<br/>[brain config apply]" --> configrepo
  brain -- "reads documents, mail, chats;<br/>signs people in [Graph API, OIDC]" --> m365
  brain -- "reads Markdown and commits<br/>[REST]" --> git
  brain -- "reads records<br/>[REST]" --> crm
  brain -- "extracts, embeds, answers<br/>[HTTPS]" --> llm

  classDef person fill:#08427b,stroke:#052e56,color:#fff
  classDef system fill:#1168bd,stroke:#0b4884,color:#fff
  classDef container fill:#438dd5,stroke:#2e6295,color:#fff
  classDef component fill:#85bbf0,stroke:#5d82a8,color:#000
  classDef external fill:#999,stroke:#6b6b6b,color:#fff
  classDef planned stroke-dasharray:5 4,stroke-width:2px
```

## 2. Containers (C4 level 2)

The deployable pieces. The deliverable is one container image (D-20) that runs
as API, worker or scheduler; parsers are libraries inside it, pinned by the
lockfile.

```mermaid
flowchart TB
  employee["Employee<br/>[Person]"]:::person
  admin["Administrator<br/>[Person]"]:::person

  subgraph cb["Company Brain [Software system]"]
    direction TB
    web["Portal<br/>[Container: web front end]<br/><i>Chat, brains, sources, merges</i>"]:::container
    api["API<br/>[Container: Python, FastAPI]<br/><i>Sessions, chat, uploads, admin</i>"]:::container
    cli["brain CLI<br/>[Container: Python]<br/><i>packs check and compile, parsers list,<br/>config check and apply</i>"]:::container
    scheduler["Scheduler<br/>[Container: Python job]<br/><i>Nightly incremental syncs</i>"]:::container
    worker["Ingestion worker<br/>[Container: Python]<br/><i>Connectors, parsers, episodes,<br/>chunks, extraction</i>"]:::container
    pg[("Postgres + pgvector<br/>[Container: PostgreSQL 17]<br/><i>Brains, sources, items, episodes,<br/>chunks, FTS, ACL, jobs:<br/>the primary record</i>")]:::container
    tgraph[("Temporal graph<br/>[Container: behind GraphStore]<br/><i>Entities and bitemporal facts,<br/>derived from episodes</i>")]:::container
    blob[("Blob storage<br/>[Container: object store]<br/><i>Original files</i>")]:::container
  end

  configrepo["Config repository<br/>[External]"]:::external
  sources["Sources<br/>[External: Microsoft 365, Git, CRM]"]:::external
  llm["Model provider<br/>[External]"]:::external

  employee -- "uses [HTTPS]" --> web
  web -- "calls [JSON/HTTPS]" --> api
  admin -- "runs at deploy" --> cli
  cli -- "reads YAML" --> configrepo
  cli -- "migrations, config [SQL]" --> pg
  api -- "reads, enqueues jobs [SQL]" --> pg
  api -- "queries" --> tgraph
  api -- "answers [HTTPS]" --> llm
  scheduler -- "enqueues syncs [SQL]" --> pg
  worker -- "takes jobs, writes episodes<br/>and chunks [SQL, SKIP LOCKED]" --> pg
  worker -- "downloads [HTTPS]" --> sources
  worker -- "stores originals" --> blob
  worker -- "writes facts" --> tgraph
  worker -- "context, embeddings,<br/>extraction [HTTPS]" --> llm

  class web,api,scheduler,tgraph,blob planned
  classDef person fill:#08427b,stroke:#052e56,color:#fff
  classDef system fill:#1168bd,stroke:#0b4884,color:#fff
  classDef container fill:#438dd5,stroke:#2e6295,color:#fff
  classDef component fill:#85bbf0,stroke:#5d82a8,color:#000
  classDef external fill:#999,stroke:#6b6b6b,color:#fff
  classDef planned stroke-dasharray:5 4,stroke-width:2px
```

Built: `brain CLI` (packs, parsers, config, uploads, migrations), Postgres
with its migrations, and the ingestion worker up to episodes and chunks. The
rest arrives with its phase.

## 3. Components of the ingestion worker (C4 level 3)

Inside the worker, one job per document. The pack side is compiled once per
`pack@version` and cached; the pipeline runs per item.

```mermaid
flowchart LR
  subgraph worker["Ingestion worker [Container]"]
    direction LR
    subgraph packside["Compiled once per pack@version"]
      direction TB
      repo["PackRepository<br/>[Component: packs.loader]<br/><i>pack@version with imports</i>"]:::component
      check["check_pack<br/>[Component: packs.check]<br/><i>ontology, taxonomies,<br/>rules, eval files</i>"]:::component
      registry["Parser registry<br/>[Component: parsers.registry]<br/><i>allowed entry points only</i>"]:::component
      compile["compile_pack + PackCache<br/>[Component: packs.compile]<br/><i>parsers built with options and Deps</i>"]:::component
      repo --> check --> compile
      registry --> compile
    end
    subgraph pipeline["Per item"]
      direction TB
      jobs["Job runner<br/>[Component: ingest.jobs]<br/><i>idempotent, retried, traced</i>"]:::component
      connectors["Connectors<br/>[Component: connectors]<br/><i>upload and folder built; SharePoint,<br/>Outlook, Teams, Git later</i>"]:::component
      selector["ParserSelector<br/>[Component: packs.compile]<br/><i>rule per item, parse_with_fallback</i>"]:::component
      parsers["Parser packages<br/>[Component: brain-parser-*]<br/><i>markdown, docling</i>"]:::component
      episodes["Episode builder<br/>[Component: ingest.episodes]<br/><i>create, keep, supersede,<br/>remove, duplicate</i>"]:::component
      chunker["Chunker<br/>[Component: ingest.chunks]<br/><i>chunks, lexical index;<br/>context and vectors later</i>"]:::component
      structural["Structural rules<br/>[Component: packs.structural]<br/><i>facts the source knows for certain</i>"]:::component
      extract["Graph extraction<br/>[Component: graph]<br/><i>ontology-guided, closes facts<br/>by cardinality</i>"]:::component
      jobs -- "download item" --> connectors
      jobs -- "RawItem" --> selector
      selector -- "parse" --> parsers
      jobs -- "ParseOutcome" --> episodes
      episodes -- "new episodes" --> chunker
      jobs -- "item metadata" --> structural
      episodes -- "new episodes" --> extract
    end
    compile -- "compiled rules" --> selector
  end

  sources["Sources<br/>[External]"]:::external
  llm["Model provider<br/>[External]"]:::external
  pg[("Postgres + pgvector<br/>[Container]")]:::container
  tgraph[("Temporal graph<br/>[Container]")]:::container
  blob[("Blob storage<br/>[Container]")]:::container

  connectors -- "HTTPS" --> sources
  connectors -- "original" --> blob
  episodes -- "episodes" --> pg
  chunker -- "chunks, tsvector" --> pg
  chunker -. "context, embeddings" .-> llm
  structural -- "structural facts" --> tgraph
  extract -- "facts" --> tgraph
  extract -. "extraction" .-> llm

  class extract,tgraph,llm planned
  classDef person fill:#08427b,stroke:#052e56,color:#fff
  classDef system fill:#1168bd,stroke:#0b4884,color:#fff
  classDef container fill:#438dd5,stroke:#2e6295,color:#fff
  classDef component fill:#85bbf0,stroke:#5d82a8,color:#000
  classDef external fill:#999,stroke:#6b6b6b,color:#fff
  classDef planned stroke-dasharray:5 4,stroke-width:2px
```

Built: everything in the pack side, `ParserSelector`, the parser packages, the
structural rules, and from phase 1 the job runner, the upload connector, the
episode builder and the chunker (without context sentences or vectors yet).
Other connectors and graph extraction come later.

## 4. Components of the API (C4 level 3)

Planned for phase 2. Routers are thin; permissions are decided in one place.

```mermaid
flowchart LR
  web["Portal<br/>[Container]"]:::container
  subgraph apic["API [Container: Python, FastAPI]"]
    direction TB
    routers["Routers<br/>[Component: FastAPI]<br/><i>chat, upload, brains,<br/>sources, merges</i>"]:::component
    auth["Session and SSO<br/>[Component: OIDC, signed cookie]<br/><i>who is asking</i>"]:::component
    access["Access<br/>[Component: one rule]<br/><i>which brains a person<br/>may use or feed</i>"]:::component
    agent["Agent<br/>[Component: a few tools]<br/><i>answers with citations</i>"]:::component
    retrieval["Hybrid retrieval<br/>[Component: per-pack profile]<br/><i>lexical + vector + RRF + rerank,<br/>graph when it helps</i>"]:::component
    enqueue["Job enqueue<br/>[Component: Postgres]<br/><i>uploads and syncs become jobs</i>"]:::component
    routers --> auth
    routers -- "may this person...?" --> access
    routers -- "question" --> agent
    agent -- "search tools" --> retrieval
    retrieval -- "allowed brains, ACL" --> access
    routers -- "upload, sync" --> enqueue
  end
  entra["Entra ID<br/>[External]"]:::external
  llm["Model provider<br/>[External]"]:::external
  pg[("Postgres + pgvector<br/>[Container]")]:::container
  tgraph[("Temporal graph<br/>[Container]")]:::container

  web -- "JSON/HTTPS" --> routers
  auth -- "OIDC" --> entra
  agent -- "answer" --> llm
  retrieval -- "chunks" --> pg
  retrieval -- "facts" --> tgraph
  enqueue -- "jobs" --> pg

  class routers,auth,access,agent,retrieval,enqueue,web,tgraph planned
  classDef person fill:#08427b,stroke:#052e56,color:#fff
  classDef system fill:#1168bd,stroke:#0b4884,color:#fff
  classDef container fill:#438dd5,stroke:#2e6295,color:#fff
  classDef component fill:#85bbf0,stroke:#5d82a8,color:#000
  classDef external fill:#999,stroke:#6b6b6b,color:#fff
  classDef planned stroke-dasharray:5 4,stroke-width:2px
```

## 5. Logical view: packages and their dependencies

Dependencies point one way: parsers know only the SDK; the core knows the SDK
and finds parsers through entry points, never by import.

```mermaid
flowchart BT
  sdk["brain-parser-sdk<br/>contract 1 · built"]
  md["brain-parser-markdown<br/>built"]
  dl["brain-parser-docling<br/>built · PDF via extra"]
  ext["third-party parser<br/>any brain-parser-*"]

  subgraph core["company-brain (core)"]
    packs["packs<br/>model · loader · ontology · taxonomy<br/>structural · check · compile · cache<br/>built"]
    parsers["parsers.registry<br/>built"]
    db["db<br/>tables · migrations<br/>built"]
    config["config<br/>brains and sources YAML<br/>built"]
    ingest["ingest · jobs · connectors<br/>episodes · chunks · upload<br/>built; more connectors planned"]
    graphmod["graph<br/>GraphStore · extraction<br/>planned"]
    api["api · agent · retrieval<br/>planned"]
    cli["cli<br/>built"]
  end

  md --> sdk
  dl --> sdk
  ext --> sdk
  packs --> sdk
  parsers --> sdk
  parsers -. "entry points, allowlist" .-> md
  parsers -. "entry points, allowlist" .-> dl
  ingest --> packs
  ingest --> parsers
  ingest --> db
  config --> db
  config --> packs
  graphmod --> packs
  api --> db
  api --> graphmod
  cli --> packs
  cli --> parsers
  cli --> config
```

## 6. Logical view: data model

Postgres is the primary record; the graph is derived from episodes and can be
rebuilt. `brains`, `sources`, `source_items`, `episodes`, `chunks` and `jobs`
exist (migrations 0001 to 0003); the rest arrive with their phases.

```mermaid
erDiagram
  BRAINS ||--o{ SOURCES : "fed by"
  SOURCES ||--o{ SOURCE_ITEMS : "lists"
  SOURCE_ITEMS ||--o{ EPISODES : "sectioned into"
  EPISODES ||--o{ CHUNKS : "split into"
  EPISODES |o--o| EPISODES : "duplicate of"
  BRAINS ||--o{ JOBS : "runs"
  SOURCE_ITEMS |o--o{ JOBS : "processed by"
  EPISODES }o--o{ FACTS : "supports"
  ENTITIES ||--o{ FACTS : "subject or object"
  BRAINS ||--o{ CONCEPTS : "owns synonyms"
  BRAINS ||--o{ ENTITY_MERGES : "records"

  BRAINS {
    text id PK
    text name
    text pack_ref "pack@version, pinned"
    text language "FTS configuration"
    jsonb access "open, members, personal"
    text state "active, archived"
  }
  SOURCES {
    text id PK
    text brain_id FK
    text type "upload, folder, sharepoint..."
    jsonb target
    jsonb filters
    text state "enabled, disabled"
  }
  SOURCE_ITEMS {
    text id PK
    text source_id FK
    text origin_id "id at the origin"
    text name
    text etag
    timestamptz modified_at
    text blob_key
    jsonb acl
    text state "active, removed"
  }
  EPISODES {
    text id PK "hash of source, item, parser, scheme, key"
    text item_id FK
    text section_key
    text content_hash
    text markdown
    text parser_name
    text parser_version
    int section_scheme
    text state "active, superseded, removed"
    text duplicate_of FK
  }
  CHUNKS {
    text id PK
    text episode_id FK
    int ordinal
    text text
    text context "context sentence (later)"
    tsvector tsv
  }
  JOBS {
    bigint id PK
    text kind
    text brain_id FK
    text status "queued, running, done, error"
    int attempts
    jsonb params
    jsonb result
  }
  ENTITIES {
    text id PK "planned"
    text type "ontology class"
    text name
  }
  FACTS {
    text id PK "planned"
    text relation
    timestamptz valid_from
    timestamptz valid_to
    text origin "extracted or structural"
  }
  CONCEPTS {
    text id PK "planned"
  }
  ENTITY_MERGES {
    text id PK "planned"
  }
```

## 7. Logical view: what a domain pack is made of

A pack is data: it selects and configures components by name and never ships
code (D-04). Verticals inherit from `core`.

```mermaid
classDiagram
  class DomainPack {
    name
    version
    imports
    requires_parsers
    retrieval: RetrievalProfile
    eval: EvalSpec
  }
  class Ontology {
    LinkML classes
    relations with cardinality
  }
  class Taxonomy {
    SKOS schemes
    labels and synonyms
  }
  class ParserRule {
    match
    use / options
    fallback / fallback_when
  }
  class StructuralRules {
    source_type
    subject
    facts
  }
  class ExtractionPrompt
  class EvalSet {
    questions
    graph probe
    annotated extraction
  }
  DomainPack --> "0..*" DomainPack : imports
  DomainPack *-- Ontology
  DomainPack *-- "0..*" Taxonomy
  DomainPack *-- "0..*" ParserRule
  DomainPack *-- StructuralRules
  DomainPack *-- ExtractionPrompt
  DomainPack *-- EvalSet
  ParserRule ..> ParserSpec : names a parser and a range
  StructuralRules ..> Ontology : validated against
  StructuralRules ..> Taxonomy : resolves concepts
```

## 8. Sequence: compiling a domain pack

Built. Runs at start-up (and in `brain packs compile`); a pack that asks for a
missing parser, a version out of range or options a parser rejects does not
compile, so nothing fails later per document.

```mermaid
sequenceDiagram
  autonumber
  participant W as Worker / CLI
  participant C as PackCache
  participant R as PackRepository
  participant K as check_pack
  participant G as Parser registry
  participant P as compile_pack
  participant F as Parser factory

  W->>C: get("sales@0")
  alt already compiled
    C-->>W: CompiledPack
  else first time for this pack@version
    C->>R: resolve("sales@0")
    R-->>C: sales@0.3.0 merged with core@1.1.0
    C->>K: check ontology, taxonomies, structural, eval
    K-->>C: report (problems → ConfigError)
    C->>G: discover_parsers(allowed)
    G->>G: allowlist checked before ep.load()
    G-->>C: installed specs and versions
    C->>P: compile_pack(resolved, installed, deps)
    P->>P: requires_parsers ranges satisfied?
    loop every parser rule
      P->>F: factory(**options, **needs)
      F-->>P: Parser, or ValueError (e.g. PDF without the pdf extra)
    end
    P-->>C: CompiledPack(selector, ontology, taxonomy, structural)
    C-->>W: CompiledPack
  end
```

## 9. Sequence: applying the configuration

Built. Brains and sources are YAML in the config repository (D-18); the
database reflects them. Dry-run by default; applying never deletes.

```mermaid
sequenceDiagram
  autonumber
  actor A as Administrator
  participant Git as Config repository
  participant CI as CI
  participant CLI as brain config apply
  participant PR as PackRepository
  participant DB as Postgres

  A->>Git: pull request: new source in brains/sales.yaml
  Git->>CI: brain config check
  CI->>PR: every brain's pack resolves
  CI-->>Git: ok / problems
  A->>Git: merge
  Note over CLI,DB: on deploy
  CLI->>DB: alembic upgrade head
  CLI->>Git: read brains/*.yaml
  CLI->>DB: read current brains and sources
  CLI->>CLI: plan: create, update, disable
  alt dry run
    CLI-->>A: the plan
  else --apply
    CLI->>DB: upsert in one transaction (never deletes data)
    CLI-->>A: applied
  end
```

## 10. Sequence: ingesting one document

Built for uploads, up to episodes and chunks. The upload stores the original
and queues a job; the worker brings the document up to date with what its row
says when the job runs. Repeating an upload with the same bytes changes
nothing.

```mermaid
sequenceDiagram
  autonumber
  actor P as Person
  participant U as Upload connector
  participant B as Blob store
  participant DB as Postgres
  participant W as Worker
  participant S as ParserSelector
  participant Pa as Parser
  participant E as Episode builder
  participant Ch as Chunker
  participant X as Graph extraction (planned)

  P->>U: brain upload add (brain, source, file)
  U->>DB: source enabled? filters (extension, size)
  alt same bytes, already ingested
    U-->>P: unchanged
  else new or changed
    U->>B: put original (content-addressed)
    U->>DB: upsert source item, queue job (one queued per document)
    U-->>P: queued
  end
  W->>DB: claim next job (FOR UPDATE SKIP LOCKED)
  W->>DB: read the item as it is now
  alt item removed
    W->>E: retire its episodes (duplicates promoted)
  else item active
    W->>B: get original, check its hash
    W->>S: select(item) with the brain's pack
    S->>Pa: parse_with_fallback
    Pa-->>W: ParseOutcome(document, parser, version, scheme)
    W->>DB: lock the item, is the hash the same?
    alt changed meanwhile
      W-->>DB: stale: write nothing, the newer job does it
    else same
      W->>E: plan and apply (keep / create / supersede / remove / duplicate)
      W->>Ch: chunk new and promoted episodes
      Ch->>DB: chunks with weighted tsvector
    end
  end
  opt planned
    W->>X: extract new episodes with the pack's ontology
  end
  W->>DB: job done with counts (or retry with backoff, or error)
```

## 11. Sequence: answering a question

Planned (phase 2 baseline; the graph joins only if the phase 3 probe shows it
pays).

```mermaid
sequenceDiagram
  autonumber
  actor U as Employee
  participant API
  participant Acc as Access
  participant Ag as Agent
  participant Rt as Hybrid retrieval
  participant DB as Postgres
  participant G as Graph
  participant M as Model provider

  U->>API: question (session cookie)
  API->>Acc: brains this person may use
  API->>Ag: question, allowed brains, history
  Ag->>M: plan tool calls
  Ag->>Rt: search(query, brains)
  par lexical and vector
    Rt->>DB: FTS over chunks (ACL filter)
    Rt->>DB: vector search over chunks (ACL filter)
  and graph, when the profile asks for it
    Rt->>G: facts near the entities named, valid now
  end
  Rt->>Rt: RRF fusion, rerank, pack profile weights
  Rt-->>Ag: passages and facts with sources
  Ag->>M: answer with citations
  Ag-->>API: answer + citations
  API-->>U: answer
```

## 12. Sequence: releasing and adopting a parser version

Built up to the release snapshot; publishing waits for a package index (D-20).

```mermaid
sequenceDiagram
  autonumber
  actor D as Parser developer
  participant P as Parser package
  participant CI as CI
  participant Core as Core lockfile
  participant Dep as Deployment

  D->>P: change code (or upgrade Docling)
  D->>P: UPDATE_GOLDENS=1 if the output changes
  D->>P: bump version (patch / minor / major + section_scheme)
  P->>CI: contract checks, goldens, check_release vs releases/last.json
  alt version does not match the change
    CI-->>D: rejected
  else ok
    D->>P: RECORD_RELEASE=1 writes releases/<version>.json
    D->>Core: uv lock picks the new version
    Core->>CI: compile every domain pack, run affected evaluations
    CI-->>Core: green
    Core->>Dep: new image
    Dep->>Dep: patch: nothing · minor: optional reprocess · major: dry-run report, approval, reprocess
  end
```

## 13. Overall architecture

All of it on one page: sources on the left, the domain pack steering every
stage, the primary record in Postgres, answers on the right.

```mermaid
flowchart LR
  subgraph cfg["Config repository"]
    packs[["Domain packs<br/>LinkML · SKOS · rules · eval"]]
    brainsyaml[["Brains and sources<br/>YAML"]]
  end

  subgraph src["Sources"]
    up[Upload]
    fd[Folder]
    sp[SharePoint / OneDrive]
    mail[Outlook · Teams]
    code[GitHub · Azure DevOps]
    crm[CRM]
  end

  subgraph image["Company Brain image"]
    direction LR
    subgraph ing["Ingestion worker"]
      con[Connectors] --> sel[ParserSelector]
      sel --> par["Parsers<br/>markdown · docling · ..."]
      par --> epi[Episode builder]
      epi --> chk[Chunker]
      epi --> stc[Structural rules]
      epi --> ext[Graph extraction]
    end
    subgraph ans["API"]
      acc[Access] --> ret[Hybrid retrieval]
      ret --> agt[Agent]
    end
    cli[brain CLI]
  end

  subgraph store["Stores"]
    pg[("Postgres + pgvector<br/>primary record")]
    gr[("Temporal graph<br/>derived")]
    bl[(Blob)]
  end

  llm{{Model provider}}
  user((Employee))

  src --> con
  con --> bl
  chk --> pg
  epi --> pg
  stc --> gr
  ext --> gr
  packs -. compiled .-> sel
  packs -. ontology .-> ext
  packs -. profile .-> ret
  brainsyaml -. config apply .-> cli
  cli --> pg
  pg --> ret
  gr --> ret
  chk -.-> llm
  ext -.-> llm
  agt -.-> llm
  user --> acc
  agt --> user
```
