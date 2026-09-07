"""Milestones D/E: map layout regions -> semantic ContentBlocks.

Rules are deliberately conservative: the textbook is authoritative, we only
group and label, never rewrite text.
"""

from __future__ import annotations

import re

from .layout import LIST_RE
from .models import bbox_union

_NOISE_RE = re.compile(r"^[A-Za-zÀ-ÿœŒ]?[0-9]?[0-9]?$")
from .models import (
    BlockType,
    ContentBlock,
    ImageObject,
    LayoutRegion,
    OCRLine,
    PageKind,
    RegionType,
)

VOCAB_ITEM_RE = re.compile(
    r"^(l[ae]s?\s|l['’è]|d[ue]\s|d['’]|un[e']|des\s|n\.m\.|n\.f\.|v\.|adj|adv|pr[ée]p|conj|"
    r"s['’er]|se\s|expr|[A-ZÀ-ÝœÀ-Ǆ])"
)
EXAMPLE_RE = re.compile(r"^(\u00ab|\u201c|\"|\u2014|\u2013\s)")


def _region_text(region: LayoutRegion) -> str:
    return " ".join(l.text for l in region.lines).strip()


NUMBERED_RE = re.compile(r"^(\d+[\.\)]?|[a-cA-C][\.\)\|])\s+")


def _is_numbered_list(region: LayoutRegion) -> bool:
    numbered = sum(1 for l in region.lines if NUMBERED_RE.match(l.text))
    return numbered >= 2


def _is_vocab_item(text: str) -> bool:
    t = text.strip()
    if len(t) > 90:
        return False
    has_marker = bool(
        re.search(r"\((m\.|f\.|pl|n\.m\.|n\.f\.)\)", t)
        or t.startswith("s'")
        or re.match(r"^[a-zà-ÿœ'’-]+( [a-zà-ÿœ'’-]+){0,4} \((m\.|f\.)\)", t)
    )
    return has_marker and VOCAB_ITEM_RE.match(t)


def region_to_block(region: LayoutRegion, page: int, kind: PageKind) -> ContentBlock:
    text = _region_text(region)
    if region.type == RegionType.TABLE:
        return ContentBlock(
            type=BlockType.TABLE, page=page, bbox=region.bbox, lines=region.lines,
            low_confidence=region.confidence,
        )
    btype = BlockType.TEXT
    if region.type == RegionType.TITLE:
        btype = BlockType.TITLE
    elif region.type == RegionType.HEADING:
        btype = BlockType.SECTION
    elif region.type in (RegionType.LIST, RegionType.TEXT) and (
        region.type == RegionType.LIST
        or sum(1 for l in region.lines if NUMBERED_RE.match(l.text)) >= 2
    ):
        numbered = _is_numbered_list(region)
        any_numbered = any(NUMBERED_RE.match(l.text) for l in region.lines)
        if numbered or (any_numbered and kind != PageKind.VOCABULARY):
            btype = BlockType.EXERCISE
        elif kind in (PageKind.EXERCISES,):
            btype = BlockType.EXERCISE
        elif all(_is_vocab_item(l.text) for l in region.lines):
            btype = BlockType.VOCABULARY
        elif kind == PageKind.VOCABULARY:
            btype = BlockType.VOCABULARY
        else:
            btype = BlockType.TEXT
    elif region.type == RegionType.TEXT and kind == PageKind.GRAMMAR:
        btype = BlockType.GRAMMAR_RULE
    elif region.type == RegionType.CAPTION:
        btype = BlockType.CAPTION

    block = ContentBlock(type=btype, page=page, bbox=region.bbox, lines=region.lines)

    if btype in (BlockType.VOCABULARY, BlockType.EXERCISE):
        # keep printed numbering/bullets: exercises must stay verbatim (spec §10)
        block.items = [l.text.strip() for l in region.lines if l.text.strip()]
        block.item_lines = [l for l in region.lines]
    elif btype == BlockType.SECTION:
        block.heading = text
    else:
        block.text = text
    block.low_confidence = region.confidence
    return block


def merge_adjacent_groups(blocks: list[ContentBlock]) -> list[ContentBlock]:
    """Merge consecutive EXERCISE / VOCABULARY blocks (split by paragraph
    rhythm) into one list, preserving order and items verbatim."""
    out: list[ContentBlock] = []
    for b in blocks:
        prev = out[-1] if out else None
        if (
            prev is not None
            and b.type == prev.type
            and b.type in (BlockType.EXERCISE, BlockType.VOCABULARY)
            and b.heading == prev.heading
            and b.bbox and prev.bbox
            and abs(b.bbox[0] - prev.bbox[0]) < 30  # same column
        ):
            prev.items = (prev.items or []) + (b.items or [])
            prev.item_lines = (prev.item_lines or []) + (b.item_lines or [])
            prev.bbox = bbox_union(prev.bbox, b.bbox)
        else:
            out.append(b)
    return out


def filter_noise(blocks: list[ContentBlock]) -> list[ContentBlock]:
    """Drop margin drop-caps, stray page numbers and other 1-3 char debris."""
    out = []
    for b in blocks:
        if b.type in (BlockType.TEXT, BlockType.SECTION, BlockType.CAPTION):
            t = (b.text or b.heading or "").strip()
            if _NOISE_RE.match(t):
                continue
        out.append(b)
    return out


def attach_headings(blocks: list[ContentBlock]) -> None:
    """Give content blocks the nearest preceding heading (for grouping)."""
    current = None
    for b in blocks:
        if b.type in (BlockType.TITLE, BlockType.SECTION):
            current = b.heading or b.text
            continue
        if b.type in (BlockType.IMAGE, BlockType.CAPTION):
            continue
        b.heading = current if b.type in (BlockType.VOCABULARY, BlockType.EXERCISE) else b.heading


def interleave_blocks(blocks: list[ContentBlock], inserts: list[ContentBlock]) -> list[ContentBlock]:
    """Insert blocks (images/tables) into the reading-ordered block list.

    An inserted block goes before the first block that horizontally overlaps
    its column and starts below its top edge — preserving column reading
    order.
    """
    merged = list(blocks)
    for ins in sorted(inserts, key=lambda b: b.bbox[1] if b.bbox else 0.0):
        if not ins.bbox:
            merged.append(ins)
            continue
        x0, y0, x1, _ = ins.bbox
        pos = len(merged)
        for i, b in enumerate(merged):
            if not b.bbox:
                continue
            bx0, by0, bx1, _ = b.bbox
            overlaps_x = bx0 < x1 + 5 and x0 < bx1 + 5
            if overlaps_x and by0 >= y0 - 2:
                pos = i
                break
        merged.insert(pos, ins)
    return merged


def interleave_images(blocks: list[ContentBlock], images: list[ImageObject], page: int) -> list[ContentBlock]:
    inserts = [
        ContentBlock(type=BlockType.IMAGE, page=page, bbox=im.bbox, ref=im.ref, image_kind=im.kind)
        for im in images
    ]
    return interleave_blocks(blocks, inserts)
