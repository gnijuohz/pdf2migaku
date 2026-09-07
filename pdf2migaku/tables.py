"""Table region detection from vector drawings (rules/borders).

Textbook grammar tables are drawn with horizontal/vertical rules. We cluster
those segments into grid candidates. Per spec §9: if reliable cell
reconstruction is not possible, keep the table as an image and put the OCR
text underneath — faithfulness over extraction.
"""

from __future__ import annotations

import io
import re

import fitz
from PIL import Image

from .models import BBox

MIN_H, MIN_V = 3, 1          # min horizontal / vertical rules
MIN_W, MIN_HGT = 140, 70     # min table size (pt)


def _segments(page: fitz.Page):
    """Extract axis-aligned line segments from vector drawings."""
    segs: list[tuple[float, float, float, float]] = []  # x0,y0,x1,y1
    for d in page.get_drawings():
        for item in d["items"]:
            if item[0] == "l":
                p1, p2 = item[1], item[2]
                segs.append((p1.x, p1.y, p2.x, p2.y))
            elif item[0] == "re":
                r = item[1]
                w, h = abs(r.x1 - r.x0), abs(r.y1 - r.y0)
                if w > 3 * h:  # thin rectangle ~= horizontal rule
                    segs.append((r.x0, r.y0, r.x1, r.y0))
                elif h > 3 * w:
                    segs.append((r.x0, r.y0, r.x0, r.y1))
    return segs


def _is_h(s) -> bool:
    return abs(s[3] - s[1]) < 2 and abs(s[2] - s[0]) > 40


def _is_v(s) -> bool:
    return abs(s[2] - s[0]) < 2 and abs(s[3] - s[1]) > 20


def _bbox_of(cluster: list[tuple]) -> BBox:
    xs = [v for s in cluster for v in (s[0], s[2])]
    ys = [v for s in cluster for v in (s[1], s[3])]
    return (min(xs), min(ys), max(xs), max(ys))


def _near(a: BBox, b: BBox, pad: float) -> bool:
    return (
        a[0] - pad <= b[2] and b[0] <= a[2] + pad
        and a[1] - pad <= b[3] and b[1] <= a[3] + pad
    )


def table_regions(page: fitz.Page) -> list[BBox]:
    segs = _segments(page)
    hs = [s for s in segs if _is_h(s)]
    vs = [s for s in segs if _is_v(s)]
    if len(hs) < MIN_H or not vs:
        return []
    # union-find: cluster segments whose bboxes are within 30 pt
    n = len(segs)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            a, b = segs[i], segs[j]
            if _near(_bbox_of([a]), _bbox_of([b]), 30):
                parent[find(i)] = find(j)
    groups: dict[int, list] = {}
    for i, s in enumerate(segs):
        groups.setdefault(find(i), []).append(s)
    tables: list[BBox] = []
    for c in groups.values():
        ch = [s for s in c if _is_h(s)]
        cv = [s for s in c if _is_v(s)]
        if len(ch) < MIN_H or len(cv) < MIN_V:
            continue
        b = _bbox_of(c)
        if (b[2] - b[0]) < MIN_W or (b[3] - b[1]) < MIN_HGT:
            continue
        # ignore page-sized frames
        if (b[2] - b[0]) > 0.95 * page.rect.width and (b[3] - b[1]) > 0.9 * page.rect.height:
            continue
        tables.append(b)
    return tables


# ---------------------------------------------------------------------------
# Scanned pages: table rules live in the pixels, not the vector layer.
# ---------------------------------------------------------------------------

_MIN_RUN_PT = 110  # a dark horizontal run at least this long is a rule


def scan_table_regions(png_bytes: bytes, zoom: float, page_w: float) -> list[BBox]:
    """Find long horizontal dark runs (table rules) in a rendered page."""
    img = Image.open(io.BytesIO(png_bytes)).convert("L")
    w, h = img.size
    min_run_px = max(30, int(_MIN_RUN_PT * zoom))
    pat = re.compile(rb"\x00{" + str(min_run_px).encode() + rb",}")

    data = img.point(lambda v: 0 if v < 170 else 255).tobytes()

    def dark_rows():
        for y in range(h):
            row = data[y * w : (y + 1) * w]
            for m in pat.finditer(row):
                yield (y, m.start(), m.end())

    # merge consecutive rows with overlapping spans -> rule segments
    rules: list[list] = []  # [y0, y1, x0, x1]
    for y, x0, x1 in dark_rows():
        placed = False
        for r in rules:
            if r[1] == y - 1 and not (x1 < r[2] - 12 or x0 > r[3] + 12):
                r[1] = y
                r[2] = min(r[2], x0)
                r[3] = max(r[3], x1)
                placed = True
                break
        if not placed:
            rules.append([y, y, x0, x1])
    # drop thick "rules" — those are big artwork text bands, not table lines
    rules = [r for r in rules if r[1] - r[0] <= 12]
    if len(rules) < 3:
        return []

    # cluster rules that are vertically close and horizontally aligned
    clusters: list[list] = []
    for r in rules:
        target = None
        for c in clusters:
            last = c[-1]
            x_overlap = min(r[3], last[3]) - max(r[2], last[2])
            span = min(r[3] - r[2], last[3] - last[2])
            if r[0] - last[1] < 90 and span > 0 and x_overlap / span > 0.6:
                target = c
                break
        if target is None:
            clusters.append([r])
        else:
            target.append(r)

    tables: list[BBox] = []
    for c in clusters:
        if len(c) < 3:
            continue
        x0 = min(r[2] for r in c) / zoom
        x1 = max(r[3] for r in c) / zoom
        y0 = min(r[0] for r in c) / zoom
        y1 = (max(r[1] for r in c) + 2) / zoom
        if (x1 - x0) < MIN_W or (y1 - y0) < MIN_HGT:
            continue
        if (x1 - x0) > 0.95 * page_w:
            continue  # full-width frame / underline decoration
        tables.append((max(0.0, x0 - 5), max(0.0, y0 - 5), x1 + 5, y1 + 5))
    return tables
