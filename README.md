# pdf2migaku

Convert **text or scanned PDFs** into structured, Migaku-reader-friendly HTML —
without ever altering the source language content.

Built for language learners: a scanned French textbook (e.g. *Édito B2, Unité 3*)
becomes a selectable, searchable, structurally faithful document that can be
imported into Migaku Reader for sentence/card mining.

## Install & run

```bash
uv sync
uv run pdf2migaku "book.pdf" --language fr --mode textbook --format both --debug --include-page-images --out out/
```

`--format` accepts `html` (default), `epub`, or `both`. The EPUB gets a
navigable TOC (one entry per source page, titled by its first heading),
EPUB 3 `<nav>` + legacy NCX, and embedded images — 14 textbook pages ≈ 5 MB.

* `--mode auto` (default) classifies the PDF automatically (TEXT / SCANNED / MIXED).
  Scanned documents use the OCR ("textbook") pipeline with no switch needed.
* `--mode textbook` forces the OCR pipeline; `--mode text` forces extraction.
* `--debug` writes per-page rendered PNGs + JSON (OCR lines, layout regions, images).
* `--include-page-images` embeds a collapsed original-page image per page (OCR verification).

macOS only for now: OCR uses the **Apple Vision framework** locally
(`pyobjc-framework-Vision`) — accurate French accents/apostrophes, no network.

## Pipeline

```
PDF → document classifier (text vs scan)
    → per page: OCR (Vision) or native text (PyMuPDF)
    → page kind (COVER/READING/VOCABULARY/GRAMMAR/…)
    → layout: bands → columns → paragraphs (geometry, never interleaves columns)
    → tables: vector rules + pixel-rule scan → original crop + OCR text under it
    → semantics: title/heading/vocabulary-group/exercise/table/image
    → HTML with data-source-page provenance, low-confidence OCR spans flagged
```

## Design rules (from the spec)

* The textbook is authoritative: **no LLM rewriting, ever.** Low-confidence OCR
  is highlighted, not "corrected".
* Coordinates are preserved through every stage (`--debug` JSON).
* Pedagogically relevant images survive; pages with almost no text keep the
  whole page as a `SOURCE_DOCUMENT` image.
* Tables that cannot be reliably reconstructed are kept as images with OCR
  text underneath — faithfulness over extraction.
* Vocabulary groups, exercise numbering and grammar example order are preserved.

## Layout of the code

| file | role |
|---|---|
| `classifier.py` | Milestone A: TEXT/SCANNED/MIXED detection |
| `ocr_vision.py` | Milestone B: replaceable OCR backends (Apple Vision) |
| `layout.py` | Milestone C: region-based layout (bands/columns/paragraphs/tables) |
| `html_out.py` | Milestone D: semantic HTML for Migaku |
| `reconstruct.py` `pages.py` | Milestone E: vocabulary/exercise/grammar semantics |
| `render.py` `tables.py` | Milestone F: images + table detection |
| `pipeline.py` `cli.py` | orchestration |

Tests: `uv run python -m unittest discover -s tests`

## Known limitations

* Scanned *table* cells on grammar pages may fall back to flat lists when no
  rules are detectable (page image still available via `--include-page-images`).
* Line-number artifacts inside scanned prose (`... diplo- 5 matiques ...`) are
  kept verbatim; repair is intentionally left to an optional future LLM pass
  (Milestone H).

