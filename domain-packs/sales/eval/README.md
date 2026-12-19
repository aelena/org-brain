# Evaluation of the sales vertical

Everything under `corpus/` is **synthetic**: the seller (Tramontana Servicios
Técnicos), its customers, competitors, people and figures are invented for
this evaluation. Any resemblance to a real company or person is accidental.
Please keep it that way: never add a real document here.

| File | What it is |
|---|---|
| `questions.yaml` | General set (spec §12): 44 questions with the expected answer and the documents to cite |
| `corpus/` | The 26 documents the questions are about, as of 15 December 2026 |
| `probe.yaml` | Format sample of the graph probe set (phase 3) |
| `extraction/` | Format sample of the annotated extraction set |

## The world of the corpus

A maintenance company sells preventive and corrective maintenance, monitoring
(its *Vigía* platform) and consulting to industry, energy and the public
sector. Seven opportunities: ACME and Ventolera del Cierzo in negotiation,
Helios Vega Alta and Northgate Cold Storage with a proposal sent, Distribuciones
del Brezo qualified, Cartonajes Lumbre won (contract CT-2026-031) and the
Valdeloma tender lost. Two competitors, Grupo Revisa and Mantelec Norte. Most
documents are in Spanish; the Northgate meeting and proposal are in English.

The corpus has the traps the spec asks for: an offer with two versions (ACME,
September and November), two price lists (2026 and 2027), a margins file only
management may read (`finanzas/`), and questions in one language about
documents in the other.

## Running it

```console
$ uv run brain eval check sales
$ uv run brain eval run sales --ingest-with notes
```

`run` needs Postgres (`BRAIN_DATABASE_URL`); it ingests the corpus into its own
brain, `br_eval_sales`, and measures how many of the documents each question
must cite are among the first `k` found. Until the parsers the `sales` pack
requires exist, `--ingest-with notes` ingests the Markdown with the `notes`
pack. Answers, refusals and permissions are scored once there is an agent
(phase 2) and document permissions.
