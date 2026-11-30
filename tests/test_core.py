import json
import unittest
from pathlib import Path

from pdf_notes.core import PageScan, build_output_name, build_parts, document_title
from pdf_notes.instruments import parse_part_label
from pdf_notes.layout import HeaderInfo, analyze_words, group_phrases
from pdf_notes.ocr import OcrWord

FIXTURE = Path(__file__).parent / "fixtures" / "header_words.json"

# Erwartete Stimme je Seite der beiden Beispiel-PDFs ("Instrument in Stimmung | Stimme").
# Die OCR-Wörter in der Fixture stammen aus echten Scans (Kopfbereich, Tesseract deu+eng).
EXPECTED = {
    "Aben_1": "",
    "Aben_2": "Flöte",
    "Aben_3": "Flöte",
    "Aben_4": "Flöte",
    "Aben_5": "Flöte",
    "Aben_6": "Oboe",
    "Aben_7": "Fagott",
    "Aben_8": "Klarinette in Es",
    "Aben_9": "Klarinette in B | 1",
    "Aben_10": "Klarinette in B | 1",
    "Aben_11": "Klarinette in B | 1",
    "Aben_12": "Klarinette in B | 1",
    "Aben_13": "Klarinette in B | 2",
    "Aben_14": "Klarinette in B | 2",
    "Aben_15": "Klarinette in B | 2",
    "Aben_16": "Klarinette in B | 2",
    "Aben_17": "Klarinette in B | 3",
    "Aben_18": "Klarinette in B | 3",
    "Aben_19": "Klarinette in B | 3",
    "Aben_20": "Klarinette in B | 3",
    "Aben_21": "Bassklarinette",
    "Aben_22": "Altsaxophon | 1",
    "Aben_23": "Altsaxophon | 2",
    "Aben_24": "Tenorsaxophon | 1",
    "Aben_25": "Tenorsaxophon | 2",
    "Aben_26": "Baritonsaxophon",
    "Aben_27": "Flügelhorn | 1",
    "Aben_28": "Flügelhorn | 1",
    "Aben_29": "Flügelhorn | 2",
    "Aben_30": "Flügelhorn | 2",
    "Aben_31": "Trompete in B | 1",
    "Aben_32": "Trompete in B | 1",
    "Aben_33": "Trompete in B | 2",
    "Aben_34": "Trompete in B | 2",
    "Aben_35": "Trompete in B | 3",
    "Aben_36": "Trompete in B | 3",
    "Aben_37": "Horn in F | 1",
    "Aben_38": "Horn in Es | 1",
    "Aben_39": "Horn in F | 2",
    "Aben_40": "Horn in Es | 2",
    "Aben_41": "Horn in F | 3",
    "Aben_42": "Horn in Es | 3",
    "Aben_43": "Tenorhorn",
    "Aben_44": "Tenorhorn",
    "Aben_45": "Bariton",
    "Aben_46": "Bariton",
    "Aben_47": "Bariton in B",
    "Aben_48": "Bariton in B",
    "Aben_49": "Posaune | 1",
    "Aben_50": "Posaune | 1",
    "Aben_51": "Posaune | 1",
    "Aben_52": "Posaune | 2",
    "Aben_53": "Posaune | 2",
    "Aben_54": "Posaune | 3",
    "Aben_55": "Posaune | 3",
    "Aben_56": "Tuba | 1",
    "Aben_57": "Tuba | 1",
    "Aben_58": "Tuba in Es",
    "Aben_59": "Tuba | 2",
    "Aben_60": "Tuba | 2",
    "Aben_61": "Tuba in B",
    "Aben_62": "Schlagzeug",
    "Aben_63": "Schlagzeug",
    "Aben_64": "Schlagzeug",
    "Mein_1": "Lyra",
    "Mein_2": "Piccolo in C",
    "Mein_3": "Flöte in C | 1",
    "Mein_4": "Flöte in C | 1",
    "Mein_5": "Flöte in C | 2",
    "Mein_6": "Klarinette in Es",
    "Mein_7": "Klarinette in B | 1",
    "Mein_8": "Klarinette in B | 1",
    "Mein_9": "Klarinette in B | 1",
    "Mein_10": "Klarinette in B | 2",
    "Mein_11": "Klarinette in B | 2",
    "Mein_12": "Klarinette in B | 2",
    "Mein_13": "Klarinette in B | 3",
    "Mein_14": "Klarinette in B | 3",
    "Mein_15": "Klarinette in B | 3",
    "Mein_16": "Bassklarinette in B",
    "Mein_17": "Oboe | 1",
    "Mein_18": "Oboe | 2",
    "Mein_19": "Fagott | 1",
    "Mein_20": "Fagott | 2",
    "Mein_21": "Sopransaxophon in B",
    "Mein_22": "Altsaxophon in Es | 1",
    "Mein_23": "Altsaxophon in Es | 2",
    "Mein_24": "Tenorsaxophon in B | 1",
    "Mein_25": "Tenorsaxophon in B | 2",
    "Mein_26": "Baritonsaxophon in Es",
    "Mein_27": "Horn in F | 1",
    "Mein_28": "Horn in F | 2",
    "Mein_29": "Horn in F | 3",
    "Mein_30": "Horn in F | 4",
    "Mein_31": "Horn in Es | 1",
    "Mein_32": "Horn in Es | 2",
    "Mein_33": "Horn in Es | 3",
    "Mein_34": "Horn in Es | 4",
    "Mein_35": "Piston in Es",
    "Mein_36": "Flügelhorn in B | 1",
    "Mein_37": "Flügelhorn in B | 1",
    "Mein_38": "Flügelhorn in B | 2",
    "Mein_39": "Flügelhorn in B | 2",
    "Mein_40": "Tenorhorn in B | 1",
    "Mein_41": "Tenorhorn in B | 1",
    "Mein_42": "Tenorhorn in B | 2",
    "Mein_43": "Tenorhorn in B | 3",
    "Mein_44": "Euphonium in C",
    "Mein_45": "Euphonium in C",
    "Mein_46": "Euphonium in B",
    "Mein_47": "Euphonium in B",
    "Mein_48": "Trompete in B | 1",
    "Mein_49": "Trompete in B | 1",
    "Mein_50": "Trompete in B | 2",
    "Mein_51": "Trompete in B | 3",
    "Mein_52": "Basstrompete in B",
    "Mein_53": "Basstrompete in B",
    "Mein_54": "Posaune in C | 1",
    "Mein_55": "Posaune in C | 2",
    "Mein_56": "Posaune in C | 3",
    "Mein_57": "Posaune in B | 1",
    "Mein_58": "Posaune in B | 2",
    "Mein_59": "Posaune in B | 3",
    "Mein_60": "Bass in C | 1",
    "Mein_61": "Bass in Es | 1",
    "Mein_62": "Bass in C | 2",
    "Mein_63": "Bass in C | 2",
    "Mein_64": "Bass in B | 2",
    "Mein_65": "Schlagzeug",
    "Mein_66": "Kleine Trommel",
    "Mein_67": "Singstimme",
}


def words(*specs):
    """Hilfsfunktion: (text, x, y, höhe) -> OcrWord mit geschätzter Breite."""
    return [OcrWord(t, x, y, x + 20 * len(t), y + h, 90) for t, x, y, h in specs]


class PartLabelTests(unittest.TestCase):
    def check(self, text, instrument, tuning="", voice=""):
        label = parse_part_label(text)
        self.assertIsNotNone(label, text)
        self.assertEqual((label.instrument, label.tuning, label.voice), (instrument, tuning, voice), text)

    def test_common_layouts(self):
        self.check("Klarinette in Bb 2", "Klarinette", "B", "2")
        self.check("2. Klarinette / B", "Klarinette", "B", "2")
        self.check("Bb-Trompete 3", "Trompete", "B", "3")
        self.check("Horn in F 1", "Horn", "F", "1")
        self.check("1.Baß / Es", "Bass", "Es", "1")
        self.check("2.Bass/ C", "Bass", "C", "2")
        self.check("1. Tenorhorn /B (Bassflügelhorn /B)", "Tenorhorn", "B", "1")

    def test_compound_names_and_abbreviations(self):
        self.check("Alt-Sax. 2", "Altsaxophon", "", "2")
        self.check("Bass-Klarinette", "Bassklarinette")
        self.check("Baryton Saxophon / Es", "Baritonsaxophon", "Es")
        self.check("Kleine Trommel", "Kleine Trommel")

    def test_ocr_errors(self):
        self.check("2. Fliigelhorn / B", "Flügelhorn", "B", "2")
        self.check("3. T rompete / B", "Trompete", "B", "3")
        self.check("3, Posaune", "Posaune", "", "3")

    def test_two_voices_on_one_page(self):
        self.check("1. u. 2. Horn in F", "Horn", "F", "1+2")

    def test_non_labels(self):
        for text in ["Mein Heimatland, Marsch", "von Milo Srajber", "ca. 108", "Solo 3", "Marsch"]:
            self.assertIsNone(parse_part_label(text), text)

    def test_unrelated_words_lower_the_score(self):
        self.assertLess(parse_part_label("Der lustige Trompeter").score, 0.75)


class LayoutTests(unittest.TestCase):
    def test_same_line_is_split_at_large_gaps(self):
        phrases = group_phrases(words(
            ("Klarinette", 140, 173, 42), ("in", 349, 184, 30), ("Bb", 398, 173, 41), ("1", 460, 172, 42),
            ("Abendrot", 1022, 181, 71),
            ("von", 2007, 187, 30), ("Milo", 2092, 176, 42), ("Srajber", 2192, 176, 53),
        ))
        self.assertEqual([p.text for p in phrases], ["Klarinette in Bb 1", "von Milo Srajber", "Abendrot"])

    def test_title_label_and_composer(self):
        info = analyze_words(words(
            ("Mein", 770, 50, 47), ("Heimatland,", 930, 50, 66), ("Marsch", 1290, 50, 47),
            ("2.", 173, 86, 35), ("Horn", 222, 86, 37), ("/F", 344, 88, 36),
            ("von", 1468, 112, 24), ("Sepp", 1556, 102, 46), ("Neumayr", 1662, 103, 46),
        ))
        self.assertEqual(info.title, "Mein Heimatland")
        self.assertEqual(info.label.display_instrument, "Horn in F")
        self.assertEqual(info.label.voice, "2")
        self.assertEqual(info.composer, "Sepp Neumayr")

    def test_tuning_on_separate_line(self):
        info = analyze_words(words(("Piccolo", 100, 100, 40), ("C", 110, 150, 40)))
        self.assertEqual(info.label.display_instrument, "Piccolo in C")


class RealScanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cls.infos = {key: analyze_words([OcrWord(*w) for w in ws]) for key, ws in data.items()}

    def test_every_page_label(self):
        for key, expected in EXPECTED.items():
            label = self.infos[key].label
            actual = f"{label.display_instrument} | {label.voice}".rstrip(" |") if label else ""
            self.assertEqual(actual, expected, key)

    def test_document_titles(self):
        for prefix, title in [("Aben", "Abendrot"), ("Mein", "Mein Heimatland")]:
            scans = [PageScan(info) for key, info in self.infos.items() if key.startswith(prefix)]
            self.assertEqual(document_title(scans, fallback="x"), title)


class PartAssemblyTests(unittest.TestCase):
    def scan(self, title="", label_text=None):
        info = HeaderInfo(phrases=[], title=title)
        if label_text:
            info.label = parse_part_label(label_text)
        return PageScan(info)

    def test_copies_continuations_and_unknown_pages(self):
        scans = [
            self.scan("Abendrot", "Flöte"),
            self.scan("Abendrot", "Flöte"),          # zweites Exemplar
            self.scan("Abendrot", "Klarinette in Bb 1"),
            self.scan(""),                            # Folgeseite ohne Kopf
            self.scan("Abendrot"),                    # Titel, aber Stimme unlesbar
        ]
        analyses, parts = build_parts(scans, "Abendrot")
        self.assertEqual([p.name for p in parts], [
            "Abendrot - Flöte",
            "Abendrot - Flöte (2)",
            "Abendrot - Klarinette in B - 1. Stimme",
            "Abendrot - Unbekannt - Seite 5",
        ])
        self.assertEqual(parts[2].pages, [2, 3])
        self.assertEqual([a.source for a in analyses], ["kopf", "kopf", "kopf", "folgeseite", "unbekannt"])
        self.assertTrue(analyses[4].needs_review)

    def test_build_output_name(self):
        self.assertEqual(build_output_name("", "", ""), "Unbekanntes Werk - Unbekannt")
        self.assertEqual(build_output_name("Abendrot", "Horn in F", "1+2"), "Abendrot - Horn in F - 1.+2. Stimme")


if __name__ == "__main__":
    unittest.main()
