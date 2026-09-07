"""Pipeline: PDF -> classify -> OCR/text -> layout -> semantic blocks -> HTML."""

from __future__ import annotations

import json
import re
from pathlib import Path

import fitz

from .classifier import classify_document
from .html_out import document_html
from .layout import GeometryLayoutBackend
from .models import (
    DocMode,
    Document,
    ImageObject,
    OCRLine,
    OCRResult,
    PageClassification,
    PageContent,
    PageKind,
)
from .pages import classify_page_content, heading_text
from .reconstruct import (
    attach_headings,
    filter_noise,
    interleave_blocks,
    merge_adjacent_groups,
    region_to_block,
)
from .render import EXPORT_ZOOM, RENDER_ZOOM, classify_image, clip_to_png, page_images, render_page_png
from .tables import scan_table_regions, table_regions
from .models import BlockType, ContentBlock


def text_lines_from_page(page: fitz.Page) -> OCRResult:
    """Native-text PDF path: PyMuPDF lines become high-confidence OCRLines."""
    lines: list[OCRLine] = []
    d = page.get_text("dict")
    for block in d.get("blocks", []):
        if block.get("type") != 0:
            continue
        for ln in block.get("lines", []):
            text = "".join(s["text"] for s in ln.get("spans", [])).strip()
            if not text:
                continue
            x0, y0, x1, y1 = ln["bbox"]
            lines.append(OCRLine(text=text, confidence=1.0, bbox=(x0, y0, x1, y1)))
    return OCRResult(lines=lines)


def extract_images(page: fitz.Page, page_no: int, assets: Path, keep_decorative: bool = False) -> list[ImageObject]:
    objs: list[ImageObject] = []
    for i, info in enumerate(page_images(page)):
        if info["area_frac"] > 0.85:
            continue  # full-page scan background, not a content image
        kind = classify_image(info["area_frac"], info["bbox"], page.rect)
        if kind == "DECORATIVE" and not keep_decorative:
            continue
        fname = f"page{page_no + 1}-img{i + 1}.jpg"
        (assets / fname).write_bytes(clip_to_png(page, info["bbox"]))
        objs.append(ImageObject(bbox=info["bbox"], ref=f"assets/{fname}", kind=kind))
    return objs


def convert(
    pdf_path: str | Path,
    out_dir: str | Path,
    language: str = "fr",
    mode: str = "auto",
    debug: bool = False,
    include_page_images: bool = False,
    keep_decorative: bool = False,
    fmt: str = "html",
    ocr_backend=None,
) -> dict:
    pdf_path = Path(pdf_path)
    out_dir = Path(out_dir)
    assets = out_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    debug_dir = out_dir / "debug"
    if debug:
        debug_dir.mkdir(exist_ok=True)

    doc = fitz.open(pdf_path)
    doc_mode, per_page = classify_document(doc)
    force_ocr = mode == "textbook" or doc_mode == DocMode.SCANNED
    if mode == "text":
        force_ocr = False

    if ocr_backend is None and force_ocr:
        from .ocr_vision import VisionOCRBackend  # heavy import only when needed
        ocr_backend = VisionOCRBackend(languages=(language, "en-US"))

    title = (doc.metadata.get("title") or "").strip() or pdf_path.stem

    document = Document(source=str(pdf_path), mode=doc_mode, language=language, title=title)
    page_png_refs: dict[int, str] = {}

    for pno, page in enumerate(doc):
        needs_ocr = force_ocr or per_page[pno] == "SCANNED"
        page_png: bytes | None = None
        if needs_ocr and ocr_backend is not None:
            png = page_png = render_page_png(page)
            ocr = ocr_backend.recognize_page(png, page.rect.width, page.rect.height, language)
            if debug:
                (debug_dir / f"page{pno + 1}-render.png").write_bytes(png)
            if include_page_images:
                # lighter JPEG for embedding (full-res PNG stays in --debug)
                ref = f"assets/page{pno + 1}-original.jpg"
                (out_dir / ref).write_bytes(clip_to_png(page, page.rect, zoom=1.5))
                page_png_refs[pno] = ref
        else:
            ocr = text_lines_from_page(page)

        pclass = classify_page_content(heading_text(ocr.lines), pno, len(doc))
        if pclass.type == PageKind.READING:
            full_text = "\n".join(l.text for l in ocr.lines)
            pclass2 = classify_page_content(full_text, pno, len(doc))
            if pclass2.type != PageKind.READING:
                pclass = PageClassification(page=pno, type=pclass2.type, confidence=0.55)

        # images
        images = extract_images(page, pno, assets, keep_decorative)
        # photo/screenshot pages: keep the whole page as source document,
        # never replace pedagogy-relevant visuals with OCR text alone (spec §11/§22)
        if needs_ocr and pclass.type != PageKind.COVER and len(ocr.lines) < 25:
            ref = f"assets/page{pno + 1}-content.jpg"
            (out_dir / ref).write_bytes(clip_to_png(page, page.rect, zoom=2.0))
            images.append(ImageObject(
                bbox=(0.0, 0.0, page.rect.width, page.rect.height),
                ref=f"assets/{ref}", kind="SOURCE_DOCUMENT",
            ))
        img_bboxes = [
            im.bbox for im in images
            if (im.bbox[2] - im.bbox[0]) < 0.9 * page.rect.width
            or (im.bbox[3] - im.bbox[1]) < 0.9 * page.rect.height
        ]

        # tables: keep original crop + OCR text underneath (spec §9/§12)
        table_blocks: list[ContentBlock] = []
        tboxes: list = []
        try:
            tboxes += table_regions(page)
            if page_png is not None:
                tboxes += scan_table_regions(page_png, RENDER_ZOOM, page.rect.width)
        except Exception:
            pass
        # drop duplicates between vector- and pixel-detected tables
        def _contained(a, b, frac=0.6):
            ax0, ay0 = max(a[0], b[0]), max(a[1], b[1])
            ax1, ay1 = min(a[2], b[2]), min(a[3], b[3])
            if ax1 <= ax0 or ay1 <= ay0:
                return 0.0
            inter = (ax1 - ax0) * (ay1 - ay0)
            aa = max(1e-6, (a[2] - a[0]) * (a[3] - a[1]))
            return inter / aa
        tboxes = [b for i, b in enumerate(tboxes)
                  if not any(_contained(b, d) > 0.6 for d in tboxes[:i])]
        if tboxes:
            inside, outside = [], []
            for l in ocr.lines:
                cx, cy = (l.bbox[0] + l.bbox[2]) / 2, (l.bbox[1] + l.bbox[3]) / 2
                (inside if any(
                    x0 - 2 <= cx <= x1 + 2 and y0 - 2 <= cy <= y1 + 2
                    for x0, y0, x1, y1 in tboxes) else outside).append(l)
            ocr = OCRResult(lines=outside)
            for ti, tb in enumerate(tboxes):
                fname = f"page{pno + 1}-table{ti + 1}.jpg"
                (assets / fname).write_bytes(clip_to_png(page, tb, zoom=2.5))
                tlines = [
                    l for l in inside
                    if (l.bbox[0] + l.bbox[2]) / 2 >= tb[0] - 2
                    and (l.bbox[0] + l.bbox[2]) / 2 <= tb[2] + 2
                    and (l.bbox[1] + l.bbox[3]) / 2 >= tb[1] - 2
                    and (l.bbox[1] + l.bbox[3]) / 2 <= tb[3] + 2
                ]
                table_blocks.append(ContentBlock(
                    type=BlockType.TABLE, page=pno + 1, bbox=tb,
                    ref=f"assets/{fname}", image_kind="TABLE", lines=tlines,
                ))

        layout = GeometryLayoutBackend(page_kind_hint=pclass.type.value)
        regions = layout.detect(ocr, page.rect.width, page.rect.height, img_bboxes + tboxes)

        if debug:
            (debug_dir / f"page{pno + 1}.json").write_text(json.dumps({
                "page": pno + 1,
                "page_kind": pclass.type.value,
                "ocr_lines": [
                    {"text": l.text, "conf": round(l.confidence, 3), "bbox": [round(v, 1) for v in l.bbox]}
                    for l in ocr.lines
                ],
                "regions": [
                    {"type": r.type.value, "order": r.reading_order,
                     "bbox": [round(v, 1) for v in r.bbox],
                     "lines": [l.text for l in r.lines]}
                    for r in regions
                ],
                "images": [{"bbox": [round(v, 1) for v in im.bbox], "kind": im.kind, "ref": im.ref} for im in images],
            }, ensure_ascii=False, indent=1))

        blocks = []
        for gi, r in enumerate(regions):
            b = region_to_block(r, pno + 1, pclass.type)
            if b.type == BlockType.TABLE and b.ref is None and b.bbox:
                pad = 6
                box = (r.bbox[0] - pad, r.bbox[1] - pad, r.bbox[2] + pad, r.bbox[3] + pad)
                fname = f"page{pno + 1}-grid{gi + 1}.jpg"
                (assets / fname).write_bytes(clip_to_png(page, box, zoom=2.5))
                b.ref = f"assets/{fname}"
            blocks.append(b)
        blocks = filter_noise(blocks)
        attach_headings(blocks)
        blocks = merge_adjacent_groups(blocks)
        inserts = [
            ContentBlock(type=BlockType.IMAGE, page=pno + 1, bbox=im.bbox, ref=im.ref, image_kind=im.kind)
            for im in images
        ] + table_blocks
        blocks = interleave_blocks(blocks, inserts)

        document.pages.append(PageContent(
            page=pno, kind=pclass.type, blocks=blocks, images=images,
        ))

    results: dict = {}
    if fmt in ("html", "both"):
        html = document_html(document, include_page_images=include_page_images, page_png_refs=page_png_refs)
        out_file = out_dir / (pdf_path.stem + ".html")
        out_file.write_text(html, encoding="utf-8")
        results["html"] = out_file
    if fmt in ("epub", "both"):
        from .epub_out import write_epub
        results["epub"] = write_epub(
            document,
            out_dir / (pdf_path.stem + ".epub"),
            out_dir,
            include_page_images=include_page_images,
            page_png_refs=page_png_refs,
        )
    doc.close()
    return results
