"""Core data model for pdf2migaku.

Coordinates are always in PDF points with origin at the TOP-LEFT of the
page (y down), regardless of source (PyMuPDF / Vision use different origins;
conversion happens at the backend boundary).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

BBox = tuple[float, float, float, float]  # x0, y0, x1, y1


def bbox_union(a: BBox, b: BBox) -> BBox:
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


class DocMode(str, Enum):
    TEXT = "text"
    SCANNED = "scanned"
    MIXED = "mixed"


class RegionType(str, Enum):
    TITLE = "title"
    HEADING = "heading"
    TEXT = "text"
    LIST = "list"
    TABLE = "table"
    EXERCISE = "exercise"
    IMAGE = "image"
    CAPTION = "caption"
    SIDEBAR = "sidebar"
    UNKNOWN = "unknown"


class BlockType(str, Enum):
    TITLE = "title"
    SECTION = "section"
    TEXT = "text"
    VOCABULARY = "vocabulary"
    GRAMMAR_RULE = "grammar_rule"
    EXAMPLE = "example"
    EXERCISE = "exercise"
    QUESTION = "question"
    INSTRUCTION = "instruction"
    TABLE = "table"
    IMAGE = "image"
    CAPTION = "caption"


class PageKind(str, Enum):
    COVER = "COVER"
    READING = "READING"
    VOCABULARY = "VOCABULARY"
    GRAMMAR = "GRAMMAR"
    EXERCISES = "EXERCISES"
    AUDIOVISUAL = "AUDIOVISUAL"
    CULTURE = "CULTURE"
    WORKSHOP = "WORKSHOP"
    MIXED = "MIXED"


@dataclass
class OCRLine:
    text: str
    confidence: float
    bbox: BBox  # x0, y0, x1, y1


@dataclass
class OCRResult:
    lines: list[OCRLine] = field(default_factory=list)


class OCRBackend:
    """Replaceable OCR interface."""

    def recognize_page(
        self, png_bytes: bytes, page_w: float, page_h: float, language: str
    ) -> OCRResult:
        raise NotImplementedError


@dataclass
class LayoutRegion:
    bbox: BBox
    type: RegionType
    confidence: float = 1.0
    reading_order: int = 0
    lines: list[OCRLine] = field(default_factory=list)
    page: int = 0


class LayoutBackend:
    def detect(self, ocr: OCRResult, page_w: float, page_h: float) -> list[LayoutRegion]:
        raise NotImplementedError


@dataclass
class ImageObject:
    """An image placed on the PDF page (from the PDF object layer)."""

    bbox: BBox
    ref: str = ""          # asset filename once extracted
    kind: str = "CONTENT"  # DECORATIVE | CONTENT | SOURCE_DOCUMENT


@dataclass
class PageClassification:
    page: int
    type: PageKind
    confidence: float = 0.5


@dataclass
class ContentBlock:
    type: BlockType
    text: Optional[str] = None
    children: list["ContentBlock"] = field(default_factory=list)
    page: int = 0
    bbox: Optional[BBox] = None
    ref: Optional[str] = None  # asset reference (image file)
    items: Optional[list[str]] = None  # for lists / vocabulary groups
    heading: Optional[str] = None
    lines: Optional[list] = None  # source OCRLine list (confidence tracking)
    item_lines: Optional[list] = None  # per-item OCRLine lists
    image_kind: Optional[str] = None  # DECORATIVE | CONTENT | SOURCE_DOCUMENT
    low_confidence: float | None = None


@dataclass
class PageContent:
    page: int
    number: Optional[int] = None  # printed page number if known
    kind: PageKind = PageKind.MIXED
    blocks: list[ContentBlock] = field(default_factory=list)
    images: list[ImageObject] = field(default_factory=list)


@dataclass
class Document:
    source: str
    mode: DocMode = DocMode.MIXED
    language: str = "fr"
    pages: list[PageContent] = field(default_factory=list)
    title: str = ""
