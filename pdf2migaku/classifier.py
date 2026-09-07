"""Milestone A: document / page type detection (TEXT vs SCANNED vs MIXED)."""

from __future__ import annotations

import fitz  # PyMuPDF

from .models import DocMode

TEXT_CHAR_THRESHOLD = 50
IMAGE_COVERAGE_THRESHOLD = 0.8
SCANNED_PAGE_FRACTION = 0.6


def page_image_coverage(page: fitz.Page) -> float:
    """Fraction of the page area covered by embedded raster images."""
    area = page.rect.width * page.rect.height
    if area <= 0:
        return 0.0
    cover = 0.0
    for info in page.get_image_info():
        r = fitz.Rect(info["bbox"])
        if r.is_valid:
            cover += max(0.0, r.get_area())
    return min(1.0, cover / area)


def classify_page(page: fitz.Page) -> str:
    text_chars = len(page.get_text().strip())
    coverage = page_image_coverage(page)
    n_images = len(page.get_images(full=True))
    n_blocks = len(page.get_text("blocks"))
    if text_chars < TEXT_CHAR_THRESHOLD and coverage > IMAGE_COVERAGE_THRESHOLD:
        return "SCANNED"
    if text_chars >= TEXT_CHAR_THRESHOLD and (n_blocks > 0 or coverage < 0.2):
        return "TEXT"
    return "SCANNED" if n_images > 0 and text_chars < TEXT_CHAR_THRESHOLD else "TEXT"


def classify_document(doc: fitz.Document) -> tuple[DocMode, list[str]]:
    per_page = [classify_page(p) for p in doc]
    n = len(per_page) or 1
    scanned = per_page.count("SCANNED")
    if scanned / n >= SCANNED_PAGE_FRACTION:
        mode = DocMode.SCANNED
    elif scanned == 0:
        mode = DocMode.TEXT
    else:
        mode = DocMode.MIXED
    return mode, per_page
