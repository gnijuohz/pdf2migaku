"""Unit tests for geometry heuristics (no PDF needed)."""

import unittest

from pdf2migaku.layout import (
    GeometryLayoutBackend,
    LIST_RE,
    _bands,
    _columns,
    _merge_paragraphs,
)
from pdf2migaku.models import OCRLine, OCRResult
from pdf2migaku.pages import classify_page_content, PageKind
from pdf2migaku.reconstruct import _is_vocab_item, filter_noise


def L(text, x0, y0, x1=None, y1=None, conf=0.99):
    x1 = x1 if x1 is not None else x0 + 100
    y1 = y1 if y1 is not None else y0 + 12
    return OCRLine(text=text, confidence=conf, bbox=(x0, y0, x1, y1))


class TestListRegex(unittest.TestCase):
    def test_matches_markers(self):
        for t in ["• puce", "2 Deux", "3) trois", "a) alpha", "1 Un"]:
            self.assertTrue(LIST_RE.match(t), t)

    def test_no_empty_match(self):
        for t in ["un hebdomadaire gratuit", "Carlos a fondé", "La France est"]:
            self.assertIsNone(LIST_RE.match(t), t)


class TestColumns(unittest.TestCase):
    def test_two_columns_split(self):
        left = [L(f"gauche ligne {i}", 50, 100 + i * 20, 300) for i in range(5)]
        right = [L(f"droite ligne {i}", 500, 100 + i * 20, 750) for i in range(5)]
        cols = _columns(left + right, 800)
        self.assertEqual(len(cols), 2)
        self.assertTrue(all(l.bbox[0] < 400 for l in cols[0]))
        self.assertTrue(all(l.bbox[0] > 400 for l in cols[1]))

    def test_heading_touching_both_columns_does_not_mask_gutter(self):
        head = L("La presse de X", 60, 90, 740)  # wide heading
        left = [L(f"gauche {i}", 50, 120 + i * 22, 300) for i in range(8)]
        right = [L(f"droite {i}", 500, 120 + i * 22, 750) for i in range(8)]
        cols = _columns([head] + left + right, 800)
        self.assertEqual(len(cols), 2)


class TestBands(unittest.TestCase):
    def test_big_gap_splits_band(self):
        a = [L("haut", 50, 100)]
        b = [L("bas", 50, 400)]
        self.assertEqual(len(_bands(a + b, 900)), 2)


class TestMerge(unittest.TestCase):
    def test_paragraph_merge(self):
        lines = [L("Première ligne du texte.", 50, 100), L("deuxième ligne.", 50, 116)]
        self.assertEqual(len(_merge_paragraphs(lines)), 1)

    def test_numbered_starts_new_paragraph(self):
        lines = [L("textu", 50, 100), L("1 Question", 50, 116)]
        self.assertEqual(len(_merge_paragraphs(lines)), 2)


class TestLayout(unittest.TestCase):
    def test_no_interleaving_two_columns(self):
        lines = [L(f"L{i}", 50, 100 + i * 20, 300) for i in range(6)]
        lines += [L(f"R{i}", 500, 100 + i * 20, 750) for i in range(6)]
        regions = GeometryLayoutBackend().detect(OCRResult(lines=lines), 800, 1000)
        texts = [r.lines[0].text for r in regions for _ in [0]]
        seq = [t for r in sorted(regions, key=lambda r: r.reading_order) for t in (l.text for l in r.lines)]
        side = lambda t: t[0]
        orders = [side(t) for t in seq if t[0] in "LR"]
        # all left before any right (column-major reading order)
        self.assertEqual(orders, ["L"] * 6 + ["R"] * 6)


class TestPagesAndVocab(unittest.TestCase):
    def test_page_kind(self):
        self.assertEqual(classify_page_content("VOCABULAIRE\nla presse", 3, 14).type, PageKind.VOCABULARY)
        self.assertEqual(classify_page_content("un texte ordinaire", 3, 14).type, PageKind.READING)

    def test_vocab_item(self):
        self.assertTrue(_is_vocab_item("l'abonnement (m.)"))
        self.assertTrue(_is_vocab_item("l'agence de presse (f.)"))
        self.assertFalse(_is_vocab_item("Je suis arrivé en France en 2006 pour étudier."))

    def test_noise_filter(self):
        from pdf2migaku.models import BlockType, ContentBlock
        blocks = [ContentBlock(type=BlockType.TEXT, text="B"), ContentBlock(type=BlockType.TEXT, text="40"),
                  ContentBlock(type=BlockType.TEXT, text="Un vrai paragraphe")]
        self.assertEqual(len(filter_noise(blocks)), 1)


if __name__ == "__main__":
    unittest.main()
