"""Phase 3: Dateinamen-Vorlage, Metadaten, Tablet-Aufbereitung, Berichte, Mappen und Besetzung."""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

from pdf_notes.core import PageScan, build_parts, document_title
from pdf_notes.export import content_box, optimize_for_tablet
from pdf_notes.instruments import PartLabel, parse_part_label
from pdf_notes.layout import HeaderInfo, analyze_words
from pdf_notes.naming import Naming, part_filename, render, unknown_fields
from pdf_notes.ocr import OcrWord
from pdf_notes.program import Musician, PartSpec, band_check, program_specs, select_part
from pdf_notes.reports import check_roster, compatible, write_overview

FIXTURES = Path(__file__).parent / "fixtures"
EXAMPLE = Path(__file__).resolve().parent.parent / "example-files" / "Mein Heimadland.pdf"


class FakeResult:
    """Genug von DocumentResult für Auswahl und Berichte, ohne PDF."""

    def __init__(self, title, labels, roster_lines=()):
        self.title, self.composer = title, "Komponist"
        self.scans = []
        for number, text in enumerate(labels):
            info = HeaderInfo(phrases=[], title=title)
            info.label = parse_part_label(text)
            self.scans.append(PageScan(info, page_index=number))
        if roster_lines:
            self.scans.insert(0, PageScan(HeaderInfo(phrases=[], roster=list(roster_lines)), page_index=len(labels)))
        self._title = title

    def assemble(self):
        return build_parts(self.scans, self.title)

    @property
    def name(self):
        return f"{self.title}.pdf"


def fixture_parts(name, fallback):
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    scans = [PageScan(analyze_words([OcrWord(*w) for w in ws]), page_index=i) for i, ws in enumerate(data.values())]
    title = document_title(scans, fallback)
    return title, build_parts(scans, title)[1]


class NamingTests(unittest.TestCase):
    def test_default_template_keeps_existing_names(self):
        for fixture, fallback in [("bugler_header_words.json", "Bugler"), ("lionking_header_words.json", "Lion King")]:
            title, parts = fixture_parts(fixture, fallback)
            for part in parts:
                self.assertEqual(part_filename(title, part, Naming()), part.name)

    def test_english_and_custom_template(self):
        title, parts = fixture_parts("bugler_header_words.json", "Bugler")
        naming = Naming("{Instrument} - {Stimme} - {Titel}", language="en", tuning_style="en")
        names = [part_filename(title, p, naming) for p in parts]
        self.assertIn("Solo Cornet in Bb - 1st - Bugler’s Holiday", names)
        self.assertIn("Baritone (Treble Clef) - Bugler’s Holiday", names)  # ohne Stimme: Trenner fällt weg

    def test_empty_fields_and_unknown_placeholders(self):
        self.assertEqual(render("{Titel} ({Instrumentname} {Stimme})", {"Titel": "Polka", "Instrumentname": "Tuba"}),
                         "Polka (Tuba)")
        self.assertEqual(render("{Titel} - {Komponist} - {Instrument}", {"Titel": "Polka", "Instrument": "Oboe"}),
                         "Polka - Oboe")
        self.assertEqual(unknown_fields("{Titel} {Stimm}"), ["Stimm"])


class TabletTests(unittest.TestCase):
    def test_black_and_white_with_cropped_margins(self):
        page = Image.new("L", (1000, 1400), 225)  # vergilbtes Papier
        draw = ImageDraw.Draw(page)
        for y in range(300, 700, 14):
            draw.line([(200, y), (800, y)], fill=60, width=2)
        shadow = Image.linear_gradient("L").resize(page.size).point(lambda v: 255 - v // 3)
        from PIL import ImageChops
        image = optimize_for_tablet(ImageChops.multiply(page, shadow))
        self.assertEqual(image.mode, "1")
        self.assertLess(image.width, 800)  # Ränder abgeschnitten
        histogram = image.convert("L").histogram()
        self.assertGreater(histogram[255], histogram[0])  # Papier weiß trotz Schatten
        self.assertIsNone(content_box(Image.new("L", (200, 200), 255)))


class ReportTests(unittest.TestCase):
    def test_roster_check_with_equivalent_names(self):
        result = FakeResult("Polka", ["Tuba 1", "Tuba 1", "Flöte", "1. Klarinette in Bb"],
                            roster_lines=["2 x Bass 1 in C", "1 x Flöte in C", "4 x Klarinette 1 in Bb", "1 x Partitur",
                                          "1 x Oboe"])
        status = {c.entry.text: c.status for c in check_roster(result)}
        self.assertEqual(status["Bass 1 in C"], "vorhanden")  # Bass = Tuba
        self.assertEqual(status["Flöte in C"], "vorhanden")  # Stimmung fehlt auf der Stimme: passt
        self.assertEqual(status["Klarinette 1 in Bb"], "zu wenig (1 von 4)")
        self.assertEqual(status["Partitur"], "fehlt")

    def test_compatible_voices(self):
        horn12 = PartLabel("Horn", "1+2", "F")
        self.assertTrue(compatible(PartLabel("Horn", "2", "F"), horn12))
        self.assertFalse(compatible(PartLabel("Horn", "3", "F"), horn12))
        self.assertFalse(compatible(PartLabel("Horn", "1", "Es"), horn12))

    def test_overview_csv_opens_in_excel(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Übersicht.csv"
            write_overview([FakeResult("Polka", ["Flöte", "2. Klarinette in B"])], path)
            raw = path.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))  # BOM: Excel erkennt UTF-8
            with path.open(encoding="utf-8-sig") as handle:
                rows = list(csv.reader(handle, delimiter=";"))
            self.assertEqual(rows[0][0], "Stück")
            self.assertEqual(rows[2][2:5], ["Klarinette in B", "B", "2. Stimme"])


class ProgramTests(unittest.TestCase):
    def setUp(self):
        self.a = FakeResult("Marsch", ["1. Horn in F", "2. Horn in F", "Tuba", "1. Flügelhorn in B"])
        self.b = FakeResult("Polka", ["1./2. Horn in F", "F HORN", "Bass", "Trompete in B 1"])

    def test_select_prefers_exact_voice(self):
        self.assertEqual(select_part(self.a, PartSpec("Horn", "F", "2")).label.voice, "2")
        self.assertEqual(select_part(self.b, PartSpec("Horn", "F", "2")).label.voice, "1+2")  # "1.+2." vor "ohne"
        self.assertEqual(select_part(self.a, PartSpec("Bass")).label.instrument, "Tuba")  # gleichwertig
        self.assertIsNone(select_part(self.b, PartSpec("Flügelhorn", "B", "1")))

    def test_program_specs_split_and_merge(self):
        specs = {s.display() for s in program_specs([self.a, self.b])}
        self.assertIn("Horn in F - 1. Stimme", specs)
        self.assertIn("Horn in F - 2. Stimme", specs)
        self.assertNotIn("Horn in F", specs)  # "F HORN" ohne Nummer landet in den nummerierten Mappen

    def test_band_check(self):
        band = [Musician("Cleo", "Flügelhorn", "B", "1"), Musician("Ben", "Horn", "F", "2")]
        self.assertEqual([(t, m.name) for t, m in band_check([self.a, self.b], band)], [("Polka", "Cleo")])


@unittest.skipUnless(EXAMPLE.exists(), "Beispiel-PDF fehlt")
class ExportIntegrationTests(unittest.TestCase):
    def test_metadata_naming_and_books(self):
        import fitz

        from pdf_notes.core import analyze_pdf
        from pdf_notes.export import export_document
        from pdf_notes.program import write_books

        result = analyze_pdf(EXAMPLE, page_limit=0)  # ohne OCR: Seiten selbst zusammenstellen
        result.scans = FakeResult("Mein Heimatland", ["1. Flöte / C", "2. Flöte / C"]).scans
        result.decisions = __import__("pdf_notes.core", fromlist=["classify_pages"]).classify_pages(result.scans, "x")
        result.title, result.composer = "Mein Heimatland", "Sepp Neumayr"
        with tempfile.TemporaryDirectory() as tmp:
            exported = export_document(result, tmp, naming=Naming("{Instrumentname} {Stimme}"))
            self.assertEqual([e.paths[0].name for e in exported], ["Flöte 1. Stimme.pdf", "Flöte 2. Stimme.pdf"])
            with fitz.open(exported[0].paths[0]) as document:  # Windows: Datei vor dem Aufräumen schließen
                meta = document.metadata
            self.assertEqual((meta["title"], meta["author"], meta["subject"]),
                             ("Mein Heimatland", "Sepp Neumayr", "Flöte in C – 1. Stimme"))
            books = write_books([result, result], Path(tmp), "Konzert")
            with fitz.open(books[0].path) as document:
                toc = document.get_toc()
            self.assertEqual([entry[1] for entry in toc], ["Mein Heimatland", "Mein Heimatland"])


if __name__ == "__main__":
    unittest.main()
