# brain-parser-docling

Company Brain parser for office documents and PDF, built on
[Docling](https://github.com/docling-project/docling). One section per heading,
with the same section keys as `brain-parser-markdown`.

| Format | MIME type | Needs |
|---|---|---|
| DOCX | `application/vnd.openxmlformats-officedocument.wordprocessingml.document` | nothing |
| PPTX | `application/vnd.openxmlformats-officedocument.presentationml.presentation` | nothing |
| HTML | `text/html`, `application/xhtml+xml` | nothing |
| PDF | `application/pdf` | the `pdf` extra |

DOCX, PPTX and HTML are read from the file's own structure, without any model,
on `docling-slim`. PDF goes through Docling's layout and table models: install
`brain-parser-docling[pdf]`, which brings torch, and the first conversion
downloads the model weights from Hugging Face (or set `artifacts_path` to a
local copy). Without the extra, build the parser with `pdf: false`; with
`pdf: true` and no extra, the factory raises, so a pack that sends PDFs here
does not compile.

| Option | Default | Meaning |
|---|---|---|
| `pdf` | `true` | Accept PDFs (needs the `pdf` extra) |
| `ocr` | `false` | `true` is not supported yet: scanned PDFs belong to a fallback parser |
| `tables` | `true` | Run the table structure model on PDFs |
| `max_heading_level` | `3` | Deeper headings stay inside their parent's section |
| `timeout_seconds` | `300` | Per-PDF conversion limit |
| `artifacts_path` | none | Local folder with Docling's model weights |

`section_scheme` 1: Docling exports the document to Markdown (the title is
`#` and each heading level adds one `#`; in a deck, each slide title is `#`),
and the key of a section is the path of its headings, each slugged and joined
with `/`. A repeated path gets `-2`, `-3`... Text before the first heading is
`_preamble`. Images are dropped; tables stay as Markdown tables. In a PDF the layout model
finds headings but rarely their level: they usually all come out as `##`, so
a PDF's sections are flat (one per heading) where a DOCX would nest them.

Golden files live in `tests/golden/` (`make_inputs.py` writes the inputs).
Regenerate the expected output deliberately with
`UPDATE_GOLDENS=1 uv run pytest packages/brain-parser-docling`; the PDF goldens
run only with the `pdf` extra installed (`uv sync --all-packages --all-extras`).
`releases/` keeps what each released version produced, and the tests reject a
version that does not match what changed since the last one; releasing records
the snapshot with `RECORD_RELEASE=1`. A new Docling release that changes the
output is a new version of this parser, as the changelog explains.
