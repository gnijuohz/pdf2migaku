"""Page rendering + image region extraction via PyMuPDF."""

from __future__ import annotations

from pathlib import Path

import fitz

RENDER_ZOOM = 300 / 72  # 300 DPI for OCR quality
EXPORT_ZOOM = 2.0

# images smaller than this fraction of the page are considered decorative
DECORATIVE_AREA_FRACTION = 0.02


def render_page_png(page: fitz.Page, zoom: float = RENDER_ZOOM) -> bytes:
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    return pix.tobytes("png")


def page_images(page: fitz.Page) -> list[dict]:
    """Placed raster images with bboxes in page coordinates."""
    infos = []
    for info in page.get_image_info(xrefs=True):
        r = fitz.Rect(info["bbox"])
        if not r.is_valid or r.is_empty:
            continue
        infos.append({"bbox": tuple(r), "xref": info.get("xref", 0), "area_frac": r.get_area() / max(1.0, page.rect.get_area())})
    return infos


def classify_image(area_frac: float, bbox, page_rect) -> str:
    x0, y0, x1, y1 = bbox
    w, h = x1 - x0, y1 - y0
    if area_frac < DECORATIVE_AREA_FRACTION or w < page_rect.width * 0.15 or h < page_rect.height * 0.08:
        return "DECORATIVE"
    if area_frac > 0.25:
        return "SOURCE_DOCUMENT"
    return "CONTENT"


def clip_to_png(page: fitz.Page, bbox, zoom: float = EXPORT_ZOOM, quality: int = 80) -> bytes:
    clip = fitz.Rect(bbox) & page.rect
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, alpha=False)
    return pix.tobytes("jpeg", jpg_quality=quality)
