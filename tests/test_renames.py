"""Kornett = Flügelhorn (fest) und eigene Bezeichnungen ("Instrumente umbenennen", Einstellung)."""

import tempfile
import unittest
from pathlib import Path

from pdf_notes import instruments
from pdf_notes.core import DocumentResult, PageScan, classify_pages
from pdf_notes.instruments import parse_part_label, set_renames
from pdf_notes.layout import analyze_words
from pdf_notes.memory import label_from_dict
from pdf_notes.ocr import OcrWord
from pdf_notes.program import Musician, select_part
from pdf_notes.review import canonical_instrument
from pdf_notes.settings import Settings, load_settings, save_settings
from pdf_notes.sources import Source


def piece(*labels):
    scans = []
    for index, text in enumerate(labels):
        words, x = [OcrWord("Polka", 300, 10, 350, 30, 90)], 10
        for part in text.split():
            words.append(OcrWord(part, x, 10, x + 10 * len(part), 30, 90))
            x += 10 * len(part) + 6
        scans.append(PageScan(analyze_words(words), page_index=index))
    return DocumentResult(Source([Path("stueck.pdf")], "stueck"), scans, "Polka", classify_pages(scans, "Polka"))


class CornetIsFlugelhornTests(unittest.TestCase):
    def test_flugelhorn_player_gets_cornet_part(self):
        result = piece("1. Kornett", "2. Kornett", "Posaune")
        part = select_part(result, Musician("Anna", "Flügelhorn", voice="2").spec)
        self.assertEqual((part.label.instrument, part.label.voice), ("Kornett", "2"))

    def test_real_flugelhorn_part_wins(self):
        result = piece("1. Kornett", "1. Flügelhorn")
        part = select_part(result, Musician("Anna", "Flügelhorn", voice="1").spec)
        self.assertEqual(part.label.instrument, "Flügelhorn")


class RenameTests(unittest.TestCase):
    def tearDown(self):
        set_renames({})

    def test_recognised_parts_get_own_name(self):
        set_renames({"Kornett": "Flügelhorn", "Bass": "Tuba"})
        label = parse_part_label("1st Bb Cornet")
        self.assertEqual((label.instrument, label.voice, label.tuning), ("Flügelhorn", "1", "B"))
        self.assertEqual((parse_part_label("Baß in Es").instrument, parse_part_label("Baß in Es").tuning),
                         ("Tuba", "Es"))
        self.assertEqual(parse_part_label("E-Baß").instrument, "E-Bass")  # anderes Instrument bleibt

    def test_whole_piece_exports_under_new_name(self):
        set_renames({"Kornett": "Flügelhorn"})
        _, parts = piece("Solo Kornett", "1. Kornett").assemble()
        self.assertEqual([p.name for p in parts], ["Polka - Solo-Flügelhorn", "Polka - Flügelhorn - 1. Stimme"])

    def test_manual_entries_stored_corrections_and_band_follow(self):
        set_renames({"Kornett": "Flügelhorn"})
        self.assertEqual(canonical_instrument("kornett"), "Flügelhorn")
        self.assertEqual(label_from_dict({"instrument": "Kornett", "voice": "1"}).instrument, "Flügelhorn")
        self.assertEqual(Musician("Ben", "Kornett").spec.instrument, "Flügelhorn")

    def test_ignores_empty_and_identical(self):
        set_renames({"Kornett": "Kornett", "": "Tuba", "Bass": " "})
        self.assertEqual(instruments.RENAMES, {})

    def test_setting_is_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            save_settings(Settings(renames={"Kornett": "Flügelhorn"}), path)
            self.assertEqual(load_settings(path).renames, {"Kornett": "Flügelhorn"})


if __name__ == "__main__":
    unittest.main()
