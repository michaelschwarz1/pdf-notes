import json
import tempfile
import unittest
from pathlib import Path

from pdf_notes.cache import OcrCache, file_key, words_from_json, words_to_json
from pdf_notes.core import (
    CONTINUATION, IGNORE, ROSTER, START, PageDecision, PageScan, assemble_parts, classify_pages,
)
from pdf_notes.instruments import PartLabel, parse_part_label
from pdf_notes.layout import HeaderInfo
from pdf_notes.ocr import OcrWord
from pdf_notes.review import canonical_instrument, normalize_voice
from pdf_notes.settings import Settings, load_settings, save_settings


def scan(title="", label_text=None):
    info = HeaderInfo(phrases=[], title=title)
    if label_text:
        info.label = parse_part_label(label_text)
    return PageScan(info)


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.scans = [
            scan("Abendrot", "Flöte"),
            scan("Abendrot"),                  # Stimme unlesbar
            scan(""),                          # Folgeseite
            scan("Abendrot", "Klarinette in Bb 1"),
        ]
        for number, item in enumerate(self.scans):
            item.page_index = number
        self.decisions = classify_pages(self.scans, "Abendrot")

    def names(self, decisions):
        analyses, parts = assemble_parts(self.scans, decisions, "Abendrot")
        return [(p.name, [i + 1 for i in p.pages]) for p in parts], analyses

    def test_automatic_decisions_are_not_manual(self):
        self.assertEqual([d.kind for d in self.decisions], [START, START, CONTINUATION, START])
        self.assertTrue(all(d.manual is False for d in self.decisions))
        _, analyses = self.names(self.decisions)
        self.assertTrue(all(a.manual is False for a in analyses))

    def test_assign_unknown_page_manually(self):
        self.decisions[1] = PageDecision.manual_start(PartLabel("Oboe", "2"))
        parts, analyses = self.names(self.decisions)
        self.assertIn(("Abendrot - Oboe - 2. Stimme", [2, 3]), parts)  # Folgeseite hängt jetzt an der Oboe
        self.assertTrue(analyses[1].manual)
        self.assertFalse(analyses[1].needs_review)

    def test_continuation_ignore_and_roster(self):
        self.decisions[1] = PageDecision.manual_kind(CONTINUATION)
        self.decisions[3] = PageDecision.manual_kind(IGNORE)
        parts, analyses = self.names(self.decisions)
        self.assertEqual(parts, [("Abendrot - Flöte", [1, 2, 3])])
        self.assertEqual(analyses[3].source, "ignoriert")
        self.assertFalse(analyses[3].needs_review)

        self.decisions[0] = PageDecision.manual_kind(ROSTER)
        parts, _ = self.names(self.decisions)
        # Nach der Besetzungsliste gibt es keine Stimme zum Anhängen: Seite 2 wird unbekannt.
        self.assertEqual(parts[0], ("Abendrot - Besetzungsliste", [1]))
        self.assertEqual(parts[1][0], "Abendrot - Unbekannt - Seite 2")

    def test_copies_are_renumbered_after_change(self):
        self.decisions[3] = PageDecision.manual_start(PartLabel("Flöte"))
        parts, _ = self.names(self.decisions)
        self.assertEqual(parts[-1][0], "Abendrot - Flöte (2)")


class UniquePathTests(unittest.TestCase):
    def test_same_name_twice_in_one_export_run(self):
        from pdf_notes.core import unique_path

        used = set()
        first = unique_path(Path("out/Abendrot/Flöte.pdf"), used)
        second = unique_path(Path("out/Abendrot/Flöte.pdf"), used)
        third = unique_path(Path("out/abendrot/FLÖTE.pdf"), used)  # Windows: Groß/klein egal
        self.assertEqual([first.name, second.name, third.name], ["Flöte.pdf", "Flöte (2).pdf", "FLÖTE (3).pdf"])


class FormHelperTests(unittest.TestCase):
    def test_normalize_voice(self):
        for text, expected in [("1", "1"), ("1+2", "1+2"), ("1, 2", "1+2"), ("1./2.", "1+2"), ("", ""), ("x", "")]:
            self.assertEqual(normalize_voice(text), expected, text)

    def test_canonical_instrument(self):
        self.assertEqual(canonical_instrument(" flügelhorn "), "Flügelhorn")
        self.assertEqual(canonical_instrument("Alphorn"), "Alphorn")  # unbekannt: wie eingegeben


class SettingsTests(unittest.TestCase):
    def test_roundtrip_and_bad_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sub" / "settings.json"
            self.assertEqual(load_settings(path), Settings())  # fehlt: Standardwerte
            save_settings(Settings(output_dir="X:/noten", group_by_instrument=True), path)
            self.assertEqual(load_settings(path).output_dir, "X:/noten")
            self.assertTrue(load_settings(path).group_by_instrument)

            path.write_text(json.dumps({"skip_copies": "ja", "unbekannt": 1, "export_format": "png"}), "utf-8")
            loaded = load_settings(path)
            self.assertFalse(loaded.skip_copies)  # falscher Typ: Standard
            self.assertEqual(loaded.export_format, "png")

            path.write_text("kein json", "utf-8")
            self.assertEqual(load_settings(path), Settings())


class CacheTests(unittest.TestCase):
    def test_roundtrip_and_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "a.pdf"
            pdf.write_bytes(b"inhalt")
            key = file_key(pdf, "0.22|True|deu+eng")
            self.assertNotEqual(key, file_key(pdf, "0.22|True|eng"))  # andere OCR-Einstellung
            renamed = pdf.rename(Path(tmp) / "b.pdf")
            self.assertEqual(key, file_key(renamed, "0.22|True|deu+eng"))  # Umbenennen egal

            cache = OcrCache(Path(tmp) / "cache")
            self.assertEqual(cache.load(key), {})
            words = [OcrWord("Flöte", 1, 2, 30, 12, 87.6)]
            cache.save(key, {"header": {"0": words_to_json(words)}})
            restored = words_from_json(cache.load(key)["header"]["0"])
            self.assertEqual((restored[0].text, restored[0].x1, restored[0].conf), ("Flöte", 30, 88))


if __name__ == "__main__":
    unittest.main()
