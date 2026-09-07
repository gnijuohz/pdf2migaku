"""Milestone C: layout analysis.

Region-based layout derived from OCR line geometry (Apple Vision gives us
line boxes; we reconstruct blocks, columns and bands from them). This avoids
interleaving independent text units that sit side by side on a textbook page.

Algorithm:
1. Drop lines that fall inside embedded-image bboxes (handled as images).
2. Split the page into horizontal BANDS at full-width blank rows.
3. Inside each band, find vertical gutter gaps -> COLUMNS.
4. Merge lines of each column into paragraph BLOCKS by vertical rhythm.
5. Classify blocks (TITLE/HEADING/LIST/TEXT/...) via font-size & marker cues.
"""

from __future__ import annotations

import re
from statistics import median

from .models import BBox, LayoutRegion, LayoutBackend, OCRLine, OCRResult, RegionType

BAND_GAP = 55          # pt of full-width white space that splits a page
COLUMN_GUTTER = 12     # min width (pt) of an empty vertical gutter
MERGE_GAP_FACTOR = 1.55  # max inter-line gap (x line height) to merge lines

LIST_RE = re.compile(
    r"^(?:\u2022|\u25b6|\u25cf|\u25e6|\u25aa|-|\u2013|\u2192|"
    r"\d+[\.\)\u2022]\s*|"
    r"\d{1,2}\s+(?=[A-ZÀ-ÖŒ«\"\u201c])|"
    r"[a-cA-C][\.\)]\s*)",
)
VOCAB_HEADWORDS = re.compile(r"^[\u00ab\u201c\"']?(l[ae]s?|d|qu|n\.|v\.|adj|adv|pr[ée]p|conj|expr)\b", re.I)

KNOWN_SECTIONS = {
    "VOCABULAIRE", "GRAMMAIRE", "COMPRÉHENSION", "EXPRESSION", "PHONOLOGIE",
    "CIVILISATION", "ATIELERS", "ATELIERS", "DÉTENTE", "INFORMER", "ANALYSER",
    "S'EXPRIMER", "PRODUCTION", "VÉRIFICATION", "OBJECTIFS", "MÉTHODE",
}


def _height(line: OCRLine) -> float:
    return max(1.0, line.bbox[3] - line.bbox[1])


def _exclude_image_lines(lines: list[OCRLine], image_bboxes: list[BBox]) -> tuple[list[OCRLine], list[OCRLine]]:
    if not image_bboxes:
        return lines, []
    inside, outside = [], []
    for ln in lines:
        cx, cy = (ln.bbox[0] + ln.bbox[2]) / 2, (ln.bbox[1] + ln.bbox[3]) / 2
        if any(
            x0 <= cx <= x1 and y0 <= cy <= y1
            for x0, y0, x1, y1 in image_bboxes
        ):
            inside.append(ln)
        else:
            outside.append(ln)
    return outside, inside


def _bands(lines: list[OCRLine], page_h: float) -> list[list[OCRLine]]:
    """Split into horizontal bands separated by full-width blank rows."""
    if not lines:
        return []
    lines = sorted(lines, key=lambda l: l.bbox[1])
    bands: list[list[OCRLine]] = [[lines[0]]]
    cur_bottom = lines[0].bbox[3]
    for ln in lines[1:]:
        if ln.bbox[1] - cur_bottom > BAND_GAP:
            bands.append([ln])
            cur_bottom = ln.bbox[3]
        else:
            bands[-1].append(ln)
            cur_bottom = max(cur_bottom, ln.bbox[3])
    return bands


def _columns(band: list[OCRLine], page_w: float) -> list[list[OCRLine]]:
    """Split a band into columns using a vertical occupancy histogram."""
    if len(band) < 2:
        return [band]
    res = 2  # pt
    w = max(1, int(page_w / res))
    # height-weighted coverage: text columns dominate, a single crossing
    # heading or margin marker does not mask a real gutter.
    occ = [0.0] * w
    for ln in band:
        x0 = max(0, int(ln.bbox[0] / res))
        x1 = min(w, int(ln.bbox[2] / res) + 1)
        h = max(1.0, ln.bbox[3] - ln.bbox[1])
        for i in range(x0, x1):
            occ[i] += h
    if not occ or max(occ) <= 0:
        return [band]
    peak = max(occ)
    low = peak * 0.15
    high = peak * 0.5
    max_cross = max(1, int(0.08 * len(band)))
    gutters: list[tuple[int, int]] = []
    start = None
    for i, v in enumerate(occ):
        if v < low and start is None:
            start = i
        elif v >= low and start is not None:
            gw = (i - start) * res
            left_used = i and any(occ[j] >= high for j in range(start))
            right_used = any(occ[j] >= high for j in range(i, w))
            if gw >= COLUMN_GUTTER and left_used and right_used:
                gutters.append((start * res, i * res))
            start = None
    # reject gutters that many lines actually straddle
    def straddles(ln, g0, g1):
        return ln.bbox[0] < g0 + 4 and ln.bbox[2] > g1 - 4
    gutters = [
        g for g in gutters
        if sum(1 for ln in band if straddles(ln, g[0], g[1])) <= max_cross
    ]
    if not gutters:
        return [band]
    # verify straddle count against actual lines; keep valid gutters
    def straddles(ln: OCRLine, g0: int, g1: int) -> bool:
        return ln.bbox[0] < g0 + 4 and ln.bbox[2] > g1 - 4
    valid = []
    for g0, g1 in gutters:
        crossing = [ln for ln in band if straddles(ln, g0, g1)]
        if len(crossing) <= max_cross:
            valid.append((g0, g1))
    if not valid:
        return [band]
    cuts = [g[0] for g in valid]
    cols: list[list[OCRLine]] = [[] for _ in range(len(cuts) + 1)]
    for ln in band:
        mid = (ln.bbox[0] + ln.bbox[2]) / 2
        idx = sum(1 for c in cuts if mid > c)
        cols[idx].append(ln)
    return [c for c in cols if c]


def _merge_paragraphs(lines: list[OCRLine]) -> list[list[OCRLine]]:
    if not lines:
        return []
    lines = sorted(lines, key=lambda l: (l.bbox[1], l.bbox[0]))
    med_h = median(_height(l) for l in lines)
    paras: list[list[OCRLine]] = [[lines[0]]]
    for prev, ln in zip(lines, lines[1:]):
        gap = ln.bbox[1] - prev.bbox[3]
        same_size = abs(_height(ln) - _height(prev)) < 0.35 * max(_height(ln), _height(prev))
        new_para_marker = bool(LIST_RE.match(ln.text)) or bool(LIST_RE.match(paras[-1][-1].text))
        # a new numbered/bulleted item always starts a new paragraph
        if gap > MERGE_GAP_FACTOR * med_h or not same_size or new_para_marker:
            paras.append([ln])
        elif gap < 0 and _height(ln) > 1.5 * med_h:
            paras.append([ln])
        else:
            paras[-1].append(ln)
    return paras


def _heading_line(line: OCRLine, med_h: float) -> bool:
    t = line.text.strip()
    vocab_like = bool(re.search(r"\((m\.|f\.|pl)\)|[a-z]\.\)$|,$", t))
    if _height(line) > 1.5 * med_h and not t.endswith(".") and not vocab_like and len(t) < 45:
        return True
    if (
        t.upper() == t
        and len(t) <= 40
        and not t.endswith((".", ")", ",", ";"))
        and re.search(r"[A-ZÀ-ÞœŒ]{3}", t)
    ):
        return True
    return False


def _segment_group(group: list[OCRLine], med_h: float) -> list[tuple[list[OCRLine], bool]]:
    """Split a merged paragraph at embedded heading lines (heading, bool)."""
    flags = [_heading_line(l, med_h) for l in group]
    segs: list[tuple[list[OCRLine], bool]] = []
    i, n = 0, len(group)
    while i < n:
        j = i
        if flags[i]:
            while j < n and flags[j]:
                j += 1
            segs.append((group[i:j], True))
        else:
            while j < n and not flags[j]:
                j += 1
            segs.append((group[i:j], False))
        i = j
    return segs


def _is_heading(group: list[OCRLine], med_h: float) -> bool:
    text = " ".join(l.text for l in group)
    if any(_heading_line(l, med_h) for l in group) and len(text) < 60:
        return True
    up = text.upper().replace(" ", "")
    for ks in KNOWN_SECTIONS:
        if ks.replace(" ", "") in up and len(text) < 60:
            return True
    return False


def _classify_head(group: list[OCRLine], med_h: float, page_top: float) -> RegionType:
    big = max(_height(l) for l in group)
    first_line = group[0].bbox[1]
    return RegionType.TITLE if big > 1.9 * med_h or first_line < page_top else RegionType.HEADING


def _classify_body(group: list[OCRLine], med_h: float, page_kind_hint: str = "") -> RegionType:
    n_list = sum(1 for l in group if LIST_RE.match(l.text))
    if n_list >= 2 or (n_list >= 1 and len(group) <= 3 and page_kind_hint == "EXERCISES"):
        return RegionType.LIST
    if page_kind_hint == "VOCABULARY" and all(
        VOCAB_HEADWORDS.match(l.text) or LIST_RE.match(l.text) or len(l.text) < 45 for l in group
    ):
        return RegionType.LIST
    return RegionType.TEXT


class GeometryLayoutBackend(LayoutBackend):
    """Derives reading-ordered regions from OCR line geometry."""

    def __init__(self, page_kind_hint: str = ""):
        self.page_kind_hint = page_kind_hint

    def detect(
        self,
        ocr: OCRResult,
        page_w: float,
        page_h: float,
        image_bboxes: list[BBox] | None = None,
    ) -> list[LayoutRegion]:
        lines, _inside = _exclude_image_lines(ocr.lines, image_bboxes or [])
        if not lines:
            return []
        med_h = median(_height(l) for l in lines)
        regions: list[LayoutRegion] = []
        order = 0
        for band in _bands(lines, page_h):
            heads = [l for l in band if _heading_line(l, med_h)]
            longs = [l for l in band if (l.bbox[2] - l.bbox[0]) > 350 and l not in heads]
            cells = [l for l in band if l not in heads and l not in longs]
            cols_full = _columns(band, page_w)
            table_region = (
                self._maybe_table(cells, page_w, med_h) if len(cols_full) == 1 else None
            )
            if table_region is not None:
                items = [table_region] + [
                    LayoutRegion(bbox=l.bbox, type=_classify_head([l], med_h, page_top=60),
                                 confidence=l.confidence, lines=[l])
                    for l in heads
                ] + [
                    LayoutRegion(bbox=l.bbox, type=RegionType.TEXT,
                                 confidence=l.confidence, lines=[l])
                    for l in longs
                ]
                items.sort(key=lambda r: r.bbox[1])
                for r in items:
                    r.reading_order = order
                    order += 1
                    regions.append(r)
                continue
            for col in _columns(band, page_w):
                for group in _merge_paragraphs(col):
                    for seg, is_head in _segment_group(group, med_h):
                        if is_head:
                            rtype = _classify_head(seg, med_h, page_top=60)
                        else:
                            rtype = _classify_body(seg, med_h, self.page_kind_hint)
                        x0 = min(l.bbox[0] for l in seg)
                        y0 = min(l.bbox[1] for l in seg)
                        x1 = max(l.bbox[2] for l in seg)
                        y1 = max(l.bbox[3] for l in seg)
                        conf = min(l.confidence for l in seg)
                        regions.append(LayoutRegion(
                            bbox=(x0, y0, x1, y1), type=rtype,
                            confidence=conf, reading_order=order, lines=seg,
                        ))
                        order += 1
        return regions

    def _maybe_table(self, band: list[OCRLine], page_w: float, med_h: float):
        """Grid-like band (many short lines spread across the page width)
        without clean column gutters: treat as a table. Per spec §9 the
        original crop is kept and the OCR text placed underneath."""
        if len(band) < 12:
            return None
        # group into visual rows; table = longest run of rows that hold 2+ cells
        rows: dict[int, list[OCRLine]] = {}
        for l in band:
            rows.setdefault(round(l.bbox[1] / 8), []).append(l)
        keys = sorted(rows)
        is_multi = [len(rows[k]) >= 2 for k in keys]
        best: list[int] = []
        cur: list[int] = []
        for k, m in zip(keys, is_multi):
            if m:
                if cur and k - cur[-1] <= 2:
                    cur.append(k)
                else:
                    if len(cur) > len(best):
                        best = cur
                    cur = [k]
            else:
                if len(cur) >= 3 and k - cur[-1] <= 2:
                    cur.append(k)
                else:
                    if len(cur) > len(best):
                        best = cur
                    cur = []
        if len(cur) > len(best):
            best = cur
        if len(best) < 3:
            return None
        cells = [l for k in best for l in rows[k]]
        if len(cells) < 10:
            return None
        med_w = median(l.bbox[2] - l.bbox[0] for l in cells)
        x0 = min(l.bbox[0] for l in cells)
        x1 = max(l.bbox[2] for l in cells)
        if med_w > 200 or (x1 - x0) < 0.45 * page_w:
            return None
        y0 = min(l.bbox[1] for l in cells)
        y1 = max(l.bbox[3] for l in cells)
        conf = min(l.confidence for l in cells)
        return LayoutRegion(
            bbox=(x0, y0, x1, y1), type=RegionType.TABLE,
            confidence=conf,
            lines=sorted(cells, key=lambda l: (round(l.bbox[1] / 6), l.bbox[0])),
        )
