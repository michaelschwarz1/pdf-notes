"""Seiten von Hand drehen: neu lesen, Zuordnungen nachziehen, Drehung merken."""

import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import fitz
from PIL import Image

from pdf_notes import core
from pdf_notes.core import (
    CONTINUATION, START, DocumentResult, PageDecision, PageScan, apply_rotations, can_rotate, classify_pages,
    read_page_rotated, replace_scan,
)
from pdf_notes.layout import analyze_words
from pdf_notes.memory import CorrectionMemory
from pdf_notes.ocr import OcrWord
from pdf_notes.sources import Source


def scan_of(words, index, rotation=0):
    return PageScan(analyze_words([OcrWord(t, x, 10, x + 10 * len(t), 30, 90) for t, x in words]),
                    page_index=index, rotation=rotation)


TRUMPET = [("Polka", 300), ("1.", 10), ("Trompete", 40)]
UNREADABLE = [("xq", 10)]


def make_result(pages, key="abc"):
    scans = [scan_of(words, i) for i, words in enumerate(pages)]
    return DocumentResult(Source([Path("stueck.pdf")], "stueck"), scans, "Polka", classify_pages(scans, "Polka"),
                          content_key=key)


class ReplaceScanTests(unittest.TestCase):
    def test_rotated_page_becomes_own_part_and_manual_decisions_stay(self):
        result = make_result([TRUMPET, UNREADABLE, UNREADABLE])
        self.assertEqual(result.decisions[1].kind, CONTINUATION)  # unlesbar: hängt an der Trompete
        manual = PageDecision.manual_kind(CONTINUATION)
        result.decisions[2] = manual

        replace_scan(result, 1, scan_of([("Polka", 300), ("Posaune", 40)], 1, rotation=90))

        self.assertEqual(result.scans[1].rotation, 90)
        self.assertEqual((result.decisions[1].kind, result.decisions[1].label.instrument), (START, "Posaune"))
        self.assertIs(result.decisions[2], manual)
        parts = result.assemble()[1]
        self.assertEqual([p.pages for p in parts], [[0], [1, 2]])

    def test_only_whole_pages_rotate(self):
        self.assertTrue(can_rotate(scan_of(TRUMPET, 0)))
        region = PageScan(analyze_words([]), page_index=0, region="oben", clip=(0, 0, 100, 50))
        self.assertFalse(can_rotate(region))


class RememberRotationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "corrections.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_rotation_is_restored_on_reopen(self):
        result = make_result([TRUMPET, UNREADABLE])
        CorrectionMemory(self.path).remember_rotation(result, 1, -90)

        reread = []

        def fake_read(document, scan, angle):
            reread.append((scan.page_index, angle))
            return scan_of([("Posaune", 40)], scan.page_index, rotation=angle)

        fresh = make_result([TRUMPET, UNREADABLE])
        with mock.patch.object(core, "open_document"), mock.patch.object(core, "read_page_rotated", fake_read):
            restored = CorrectionMemory(self.path).apply(fresh)
        self.assertEqual(reread, [(1, 270)])
        self.assertEqual(restored, 1)
        self.assertEqual(fresh.decisions[1].label.instrument, "Posaune")
        self.assertEqual(fresh.assemble()[0][1].instrument, "Posaune")

    def test_nothing_to_do_without_change(self):
        result = make_result([TRUMPET])
        with mock.patch.object(core, "open_document") as opened:
            self.assertEqual(apply_rotations(result, {0: 0, 5: 90}), 0)  # schon so gelesen / Seite fehlt
        opened.assert_not_called()


def _ocr_available() -> bool:
    try:
        from pdf_notes.ocr import ocr_words
        ocr_words(Image.new("L", (40, 20), 255))
        return True
    except Exception:  # pragma: no cover - Rechner ohne Tesseract
        return False


@unittest.skipUnless(_ocr_available(), "Tesseract fehlt")
class ReadRotatedTests(unittest.TestCase):
    def test_sideways_scan_is_readable_after_turning_right(self):
        upright = fitz.open()
        page = upright.new_page(width=595, height=842)
        page.insert_text((40, 60), "1. Trompete in B", fontsize=24)
        page.insert_text((200, 110), "Abendrot Polka", fontsize=30)
        pix = page.get_pixmap(dpi=150)
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples).rotate(90, expand=True)
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        sideways = fitz.open()  # quer eingescannt: Kopfzeile steht links, von unten nach oben
        sideways.new_page(width=842, height=595).insert_image(fitz.Rect(0, 0, 842, 595), stream=buffer.getvalue())

        scan = read_page_rotated(sideways, PageScan(analyze_words([]), page_index=0), 90)
        self.assertEqual(scan.rotation, 90)
        self.assertEqual((scan.label.instrument, scan.label.voice, scan.label.tuning), ("Trompete", "1", "B"))


if __name__ == "__main__":
    unittest.main()
