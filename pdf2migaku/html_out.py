"""Milestone D: semantic HTML output for Migaku Reader.

- selectable text (never OCR-image-only when text was extracted)
- section semantics: vocabulary groups, grammar, exercises
- data-source-page provenance on every page section
- low-confidence OCR spans flagged, NEVER silently corrected
"""

from __future__ import annotations

import html as _html
from typing import Iterable

from .models import BlockType, ContentBlock, Document, PageContent

LOW_CONF = 0.85

CSS = """
body { font-family: -apple-system, "Helvetica Neue", serif; max-width: 46em;
       margin: 2em auto; padding: 0 1em; line-height: 1.55; color: #1c1c1c; }
section.page { margin-bottom: 3em; padding-bottom: 1.5em; border-bottom: 1px dashed #bbb; }
h1.unit-title { font-size: 1.6em; letter-spacing: .04em; }
h2, h3 { margin-top: 1.2em; }
.vocabulary-group { background: #f7f5ef; border-left: 3px solid #c9b98a;
                    padding: .6em 1em; margin: 1em 0; }
.vocabulary-group p { margin: .15em 0; }
section.exercise { border: 1px solid #ddd; border-radius: 6px; padding: .6em 1em; margin: 1em 0; }
figure { margin: 1.2em 0; text-align: center; }
figure img { max-width: 100%; height: auto; border: 1px solid #ddd; }
figcaption { font-size: .8em; color: #777; margin-top: .3em; }
span.ocr-low { background: #fff3cd; }
.page-prov { font-size: .75em; color: #999; }
.extracted-text { font-size: .9em; color: #444; margin: -.4em 0 1.2em; }
.original-page img { max-width: 100%; opacity: .9; border: 1px solid #ccc; }
details.original-page { margin: .8em 0; }
"""


def esc(s: str) -> str:
    return _html.escape(s, quote=False)


def lines_html(lines: Iterable, sep: str = " ") -> str:
    parts = []
    for ln in lines:
        t = esc(ln.text)
        if ln.confidence < LOW_CONF:
            parts.append(f'<span class="ocr-low" title="OCR confidence {ln.confidence:.2f}">{t}</span>')
        else:
            parts.append(t)
    return sep.join(parts)


def block_html(b: ContentBlock, include_provenance: bool = False) -> str:
    if b.type == BlockType.TITLE:
        return f'<h1 class="unit-title">{esc(b.text or "")}</h1>'
    if b.type == BlockType.SECTION:
        return f'<h2>{esc(b.heading or b.text or "")}</h2>'
    if b.type == BlockType.TEXT:
        inner = lines_html(b.lines) if b.lines else esc(b.text or "")
        return f"<p>{inner}</p>"
    if b.type == BlockType.GRAMMAR_RULE:
        inner = lines_html(b.lines) if b.lines else esc(b.text or "")
        return f'<div class="grammar-rule"><p>{inner}</p></div>'
    if b.type == BlockType.VOCABULARY:
        head = f"<h3>{esc(b.heading)}</h3>" if b.heading else ""
        if b.item_lines:
            items = "".join(
                f"<p>{lines_html([ln])}</p>" for ln in (b.item_lines or [])
            )
        else:
            items = "".join(f"<p>{esc(i)}</p>" for i in (b.items or []))
        return f'<div class="vocabulary-group">{head}{items}</div>'
    if b.type == BlockType.EXERCISE:
        head = f"<h3>{esc(b.heading)}</h3>" if b.heading else ""
        lis = "".join(f"<li>{esc(i)}</li>" for i in (b.items or []))
        return f'<section class="exercise">{head}<ol>{lis}</ol></section>'
    if b.type == BlockType.IMAGE:
        kind = b.image_kind or "CONTENT"
        return (
            f'<figure class="img-{kind.lower()}" data-source-page="{b.page}">'
            f'<img src="{esc(b.ref or "")}" alt="{kind.lower()}">'
            f"<figcaption>{kind}</figcaption></figure>"
        )
    if b.type == BlockType.TABLE:
        inner = lines_html(b.lines, sep="<br>") if b.lines else ""
        return (
            f'<figure class="img-table" data-source-page="{b.page}">'
            f'<img src="{esc(b.ref or "")}" alt="table (original)">'
            f"<figcaption>Table — original</figcaption></figure>"
            f'<div class="extracted-text">{inner}</div>'
        )
    if b.type == BlockType.CAPTION:
        return f'<p class="caption">{esc(b.text or "")}</p>'
    return f"<p>{esc(b.text or '')}</p>"


def page_html(p: PageContent, include_page_images: bool = False, page_png_ref: str | None = None) -> str:
    parts = [f'<section class="page page-kind-{p.kind.value.lower()}" data-source-page="{p.page + 1}">']
    for b in p.blocks:
        parts.append(block_html(b))
    if include_page_images and page_png_ref:
        parts.append(
            f'<details class="original-page"><summary>Original page {p.page + 1}</summary>'
            f'<img src="{esc(page_png_ref)}" alt="original page {p.page + 1}"></details>'
        )
    parts.append("</section>")
    return "\n".join(parts)


def document_html(
    doc: Document,
    include_page_images: bool = False,
    page_png_refs: dict[int, str] | None = None,
) -> str:
    title = doc.title or "Converted document"
    body = [page_html(p, include_page_images, (page_png_refs or {}).get(p.page)) for p in doc.pages]
    toc = "".join(
        f'<a href="#" data-source-page="{p.page + 1}">p.{p.page + 1}</a> · ' for p in doc.pages
    )
    return f"""<!DOCTYPE html>
<html lang="{doc.language}">
<head>
<meta charset="utf-8">
<meta name="generator" content="pdf2migaku">
<title>{esc(title)}</title>
<style>{CSS}</style>
</head>
<body>
<header><h1>{esc(title)}</h1><p class="page-prov">{len(doc.pages)} pages · mode {doc.mode.value}</p></header>
{toc}
{chr(10).join(body)}
</body>
</html>"""
