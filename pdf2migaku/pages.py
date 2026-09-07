"""Page-level classification (Milestone: spec §18) using OCR keyword cues."""

from __future__ import annotations

import re

from .models import PageKind, PageClassification

# case-sensitive on purpose: exercise labels like "Vocabulaire 5 ..." must
# not classify a reading page as a vocabulary page
RULES: list[tuple[PageKind, re.Pattern, float]] = [
    (PageKind.VOCABULARY, re.compile(r"VOCABULAIRE"), 0.95),
    (PageKind.GRAMMAR, re.compile(r"GRAMMAIRE"), 0.95),
    (PageKind.AUDIOVISUAL, re.compile(r"(AUDIO|VID[ÉE]O|CIN[ÉE]MA)"), 0.6),
    (PageKind.CULTURE, re.compile(r"CIVILISATION"), 0.9),
    (PageKind.WORKSHOP, re.compile(r"ATELIER(S)?\b"), 0.8),
    (PageKind.EXERCISES, re.compile(r"(EXERCICE|ENTRA[ÎI]NEMENT|V[ÉE]RIFICATION)"), 0.7),
]


def heading_text(ocr_lines) -> str:
    """Only heading-ish lines (tall glyphs or ALL-CAPS) drive page type."""
    from statistics import median
    if not ocr_lines:
        return ""
    med_h = median(ln.bbox[3] - ln.bbox[1] for ln in ocr_lines)
    keep = []
    for ln in ocr_lines:
        h = ln.bbox[3] - ln.bbox[1]
        t = ln.text.strip()
        if h > 1.3 * med_h or (t.upper() == t and len(t) <= 40 and re.search(r"[A-ZÀ-Þ]{4}", t)):
            keep.append(t)
    return "\n".join(keep)


def classify_page_content(ocr_text: str, page_index: int, n_pages: int) -> PageClassification:
    if page_index == 0:
        return PageClassification(page=page_index, type=PageKind.COVER, confidence=0.9)
    scores: dict[PageKind, float] = {}
    for kind, pat, conf in RULES:
        if pat.search(ocr_text):
            scores[kind] = max(scores.get(kind, 0), conf)
    if not scores:
        return PageClassification(page=page_index, type=PageKind.READING, confidence=0.5)
    kind = max(scores, key=scores.get)
    return PageClassification(page=page_index, type=kind, confidence=scores[kind])
