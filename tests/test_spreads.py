"""Doppelseiten: Erkennung am Bild, Zuordnung der Hälften und Export gedrehter Vorlagen."""

import tempfile
import unittest
from pathlib import Path

import fitz
from PIL import Image, ImageDraw

from pdf_notes.core import CONTINUATION, START, PageScan, classify_pages
from pdf_notes.export import append_units
from pdf_notes.layout import analyze_words
from pdf_notes.ocr import OcrWord
from pdf_notes.spreads import find_spread_in_image

W, H = 660, 467  # A3 quer bei 40 dpi


def staves(draw, x0, x1, top=60, rows=6):
    for row in range(rows):
        for line in range(5):
            y = top + row * 60 + line * 6
            draw.line((x0, y, x1, y), fill=0, width=1)


def sheet(left=True, right=True, across=False, streak=False, size=(W, H)):
    image = Image.new("L", size, 245)  # leicht graues Papier
    draw = ImageDraw.Draw(image)
    w = size[0]
    if across:
        staves(draw, 30, w - 30)
    else:
        if left:
            staves(draw, 30, w // 2 - 25)
        if right:
            staves(draw, w // 2 + 25, w - 30)
    if streak:
        draw.line((w // 2, 0, w // 2, size[1]), fill=60, width=3)  # Falz im Bund
    return image


class DetectSpreadTests(unittest.TestCase):
    def test_two_pages_side_by_side(self):
        spread = find_spread_in_image(sheet())
        self.assertIsNotNone(spread)
        self.assertAlmostEqual(spread.split, 0.5, places=2)
        self.assertFalse(spread.left_blank or spread.right_blank)

    def test_fold_in_gutter_is_bridged(self):
        self.assertIsNotNone(find_spread_in_image(sheet(streak=True)))

    def test_blank_left_half(self):
        spread = find_spread_in_image(sheet(left=False))
        self.assertTrue(spread.left_blank)
        self.assertFalse(spread.right_blank)

    def test_single_landscape_page_stays_whole(self):
        self.assertIsNone(find_spread_in_image(sheet(across=True)))

    def test_march_card_format_stays_whole(self):
        self.assertIsNone(find_spread_in_image(sheet(size=(490, 383))))  # Seitenverhältnis 1,28

    def test_portrait_and_empty(self):
        self.assertIsNone(find_spread_in_image(sheet(size=(467, 660))))
        self.assertIsNone(find_spread_in_image(Image.new("L", (W, H), 250)))


def line(text, x, y, height):
    words, cursor = [], x
    for part in text.split():
        word = OcrWord(part, cursor, y, cursor + 0.55 * height * len(part), y + height, 92)
        words.append(word)
        cursor = word.x1 + 0.3 * height
    return words


def half(region, *lines):
    clip = (0, 0, 596, 842) if region == "links" else (596, 0, 1192, 842)
    words = [w for ws in lines for w in ws]
    return PageScan(analyze_words(words), analyze_words(words), page_index=0, region=region, clip=clip)


class SpreadClassificationTests(unittest.TestCase):
    def test_left_half_takes_part_from_running_header_on_the_right(self):
        title = line("Der Lindenbaum", 134, 30, 35)
        left = half("links", title, line("1.tubainc", 34, 40, 13), line("25 E-Baß", 120, 112, 9))
        right = half("rechts", line("Der Lindenbaum / 1. Tuba in C", 830, 39, 7))
        decisions = classify_pages([left, right], "Der Lindenbaum")
        self.assertEqual([d.kind for d in decisions], [START, CONTINUATION])
        self.assertEqual((decisions[0].label.instrument, decisions[0].label.voice), ("Tuba", "1"))
        self.assertGreaterEqual(decisions[0].confidence, 0.85)

    def test_two_different_parts_with_titles_stay_apart(self):
        title_left = line("Der Lindenbaum", 134, 30, 35)
        title_right = line("Der Lindenbaum", 730, 30, 35)
        left = half("links", title_left, line("1. Horn in F", 34, 40, 10))
        right = half("rechts", title_right, line("2. Horn in F", 630, 40, 10),
                     line("Der Lindenbaum / 2. Horn in F", 830, 80, 7))
        decisions = classify_pages([left, right], "Der Lindenbaum")
        self.assertEqual([d.kind for d in decisions], [START, START])
        self.assertEqual([d.label.voice for d in decisions], ["1", "2"])


class RotatedExportTests(unittest.TestCase):
    def test_halves_of_rotated_sheet_are_cut_correctly(self):
        """A3-Scan mit /Rotate 90: Jede Hälfte zeigt genau ihren Teil, aufrecht."""
        source = fitz.open()
        page = source.new_page(width=842, height=1192)  # hochkant gespeichert, quer angezeigt
        page.set_rotation(90)
        visible = page.rect  # 1192 x 842
        for x, color in ((visible.width * 0.25, (1, 0, 0)), (visible.width * 0.75, (0, 0, 1))):
            box = fitz.Rect(x - 100, 300, x + 100, 500) * page.derotation_matrix
            page.draw_rect(box, color=color, fill=color)
        exported = fitz.open()
        units = [PageScan(analyze_words([]), page_index=0, region=name, clip=clip)
                 for name, clip in (("links", (0, 0, 596, 842)), ("rechts", (596, 0, 1192, 842)))]
        append_units(exported, source, units)
        self.assertEqual(len(exported), 2)
        for out, expected in zip(exported, ((255, 0, 0), (0, 0, 255))):
            self.assertEqual((round(out.rect.width), round(out.rect.height)), (596, 842))
            pix = out.get_pixmap(dpi=20)
            center = pix.pixel(pix.width // 2, round(pix.height * 400 / 842))
            self.assertEqual(center, expected)


if __name__ == "__main__":
    unittest.main()
