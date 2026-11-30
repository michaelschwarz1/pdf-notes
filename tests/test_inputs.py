"""Bilder als Eingabe, Foto-Korrektur und Drehungserkennung."""

import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from pdf_notes.sources import (
    estimate_skew, find_paper_corners, group_sources, images_to_pdf, perspective_coefficients, straighten_photo,
)

EXAMPLE = Path(__file__).resolve().parent.parent / "example-files" / "Abendrot Polka.pdf"


def sheet(width=1240, height=1754, staves=10):
    """Weißes Blatt mit Notenzeilen (je 5 Linien) und etwas Text oben."""
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    for staff in range(staves):
        top = 250 + staff * 140
        for line in range(5):
            y = top + line * 14
            draw.line([(80, y), (width - 80, y)], fill="black", width=2)
    draw.rectangle([(80, 80), (500, 130)], fill="black")
    return image


class GroupingTests(unittest.TestCase):
    def test_images_per_folder_pdfs_single(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Polka").mkdir()
            files = [root / "Polka" / n for n in ("Foto 10.jpg", "Foto 2.jpg", "Foto 1.JPG")]
            files += [root / "Marsch.pdf", root / "notiz.txt", root / "Einzel.png"]
            for f in files:
                f.write_bytes(b"")
            sources = group_sources(files)
            by_name = {s.name: s for s in sources}
            self.assertEqual(set(by_name), {"Polka", "Marsch", "Einzel"})
            self.assertEqual([p.name for p in by_name["Polka"].paths], ["Foto 1.JPG", "Foto 2.jpg", "Foto 10.jpg"])
            self.assertTrue(by_name["Polka"].is_images)
            self.assertFalse(by_name["Marsch"].is_images)


class ImageToPdfTests(unittest.TestCase):
    def test_multipage_tiff_and_downscaling(self):
        with tempfile.TemporaryDirectory() as tmp:
            tiff = Path(tmp) / "scan.tif"
            big = sheet(4000, 5660)
            big.save(tiff, save_all=True, append_images=[sheet()])
            document = images_to_pdf([tiff], correct_photos=False)
            self.assertEqual(len(document), 2)
            self.assertAlmostEqual(document[0].rect.height / document[0].rect.width, 5660 / 4000, places=2)
            image = document[0].get_images()[0]
            self.assertLessEqual(max(image[2], image[3]), 3500)  # auf Druckauflösung verkleinert


class PhotoCorrectionTests(unittest.TestCase):
    def photo(self, corners, size=(1600, 2100)):
        page = sheet()
        coefficients = perspective_coefficients(corners, [(0, 0), (page.width, 0), (page.width, page.height),
                                                          (0, page.height)])
        background = Image.new("RGB", size, (70, 60, 50))
        warped = page.transform(size, Image.PERSPECTIVE, coefficients, Image.BICUBIC)
        mask = Image.new("L", size, 0)
        ImageDraw.Draw(mask).polygon(corners, fill=255)
        background.paste(warped, (0, 0), mask)
        return background

    def test_finds_paper_in_photo(self):
        corners = [(230, 180), (1380, 260), (1450, 1950), (150, 1880)]
        found = find_paper_corners(self.photo(corners))
        for (x, y), (fx, fy) in zip(corners, found):
            self.assertLess(abs(x - fx) + abs(y - fy), 20)

    def test_scan_without_background_is_left_alone(self):
        self.assertIsNone(find_paper_corners(sheet()))
        self.assertEqual(straighten_photo(sheet()).size, sheet().size)

    def test_skew(self):
        for angle in (-2.5, 1.5, 3.0):
            tilted = sheet().rotate(angle, fillcolor="white")
            self.assertAlmostEqual(estimate_skew(tilted), -angle, delta=0.3)
        self.assertEqual(estimate_skew(sheet()), 0.0)


@unittest.skipUnless(EXAMPLE.exists(), "Beispiel-PDF fehlt")
class RotationTests(unittest.TestCase):
    def test_detects_rotated_pages(self):
        import fitz

        from pdf_notes.core import detect_rotation
        from pdf_notes.ocr import configure_ocr

        if not configure_ocr().languages:
            self.skipTest("Tesseract nicht verfügbar")
        source = fitz.open(EXAMPLE)
        for turn, expected in [(0, 0), (90, 270), (180, 180), (270, 90)]:
            document = fitz.open()
            document.insert_pdf(source, from_page=8, to_page=8)
            # Die Scans haben bereits eine Drehung im PDF; zusätzlich drehen, nicht ersetzen.
            document[0].set_rotation((document[0].rotation + turn) % 360)
            self.assertEqual(detect_rotation(document[0], []), expected, turn)


if __name__ == "__main__":
    unittest.main()
