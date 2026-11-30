import json
import tempfile
import unittest
from pathlib import Path

from pdf_notes.core import (
    PageScan, build_output_name, build_parts, document_title, drop_title_labels, export_root, title_read_as_label,
)
from pdf_notes.gui import find_pdfs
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
    "Aben_51": "Posaune in B | 1",
    "Aben_52": "Posaune | 2",
    "Aben_53": "Posaune in B | 2",
    "Aben_54": "Posaune | 3",
    "Aben_55": "Posaune in B | 3",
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

    def test_first_named_instrument_wins(self):
        # Flötenstimme mit Wechsel auf Piccolo; ein alleinstehendes "Piccolo" bleibt Piccolo.
        self.check("Flute & C Piccolo", "Flöte")
        self.check("Piccolo", "Piccolo")
        self.check("Eb Alto Clarinet", "Altklarinette", "Es")  # gleicher Anfang: längerer Name

    def test_ocr_errors(self):
        self.check("2. Fliigelhorn / B", "Flügelhorn", "B", "2")
        self.check("3. T rompete / B", "Trompete", "B", "3")
        self.check("3, Posaune", "Posaune", "", "3")

    def test_two_voices_on_one_page(self):
        self.check("1. u. 2. Horn in F", "Horn", "F", "1+2")

    def test_english_labels(self):
        self.check("Ist Eb ALTO SAXOPHONE", "Altsaxophon", "Es", "1")  # OCR: "1st" -> "Ist"
        self.check("E> BARITONE SAXOPHONE", "Baritonsaxophon", "Es")  # OCR: "E♭" -> "E>"
        self.check("Ist & 2nd Bb TRUMPETS", "Trompete", "B", "1+2")
        self.check("Bb BASS CLARINET", "Bassklarinette", "B")
        self.check("STRING BASS", "Kontrabass")
        self.check("PERCUSSION", "Schlagzeug")

    def test_page_marker_clef_and_solo(self):
        label = parse_part_label("2nd Solo Cornet - 3")
        self.assertEqual((label.instrument, label.voice, label.page, label.solo), ("Kornett", "2", 3, True))
        label = parse_part_label("Baritone T.C. - 2")
        self.assertEqual((label.display_instrument, label.page), ("Bariton (Violinschlüssel)", 2))
        self.assertEqual(parse_part_label("TUBA in Bb Treble Clef").display_instrument, "Tuba in B (Violinschlüssel)")
        self.assertLess(parse_part_label("Bb Cornet Trio with Band").score, 0.75)  # Untertitel, keine Stimme

    def test_roman_numerals(self):
        self.check("Trumpet III", "Trompete", "", "3")
        self.check("Trumpet II in Bb", "Trompete", "B", "2")
        self.check("II. Posaune", "Posaune", "", "2")
        self.check("Horn I in F", "Horn", "F", "1")
        self.check("Trompete I/II", "Trompete", "", "1+2")
        self.check("Posaune 1 in B", "Posaune", "B", "1")  # Stimmnummer vor der Stimmung
        self.assertIsNone(parse_part_label("I Got Rhythm"))

    def test_solo_variants(self):
        for text in ["Solo Flügelhorn", "Soloflügelhorn", "Solo-Flgh.", "Flügelhorn Solo", "SOLO FLÜGELHORN"]:
            label = parse_part_label(text)
            self.assertEqual(label.display_instrument, "Solo-Flügelhorn", text)
            self.assertEqual(label.instrument, "Flügelhorn", text)  # gleicher Instrumentenordner
        self.assertEqual(parse_part_label("1. Flgh. / B").display_instrument, "Flügelhorn in B")
        self.assertFalse(parse_part_label("Flügelhorn 1").solo)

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


class TitleWithInstrumentTests(unittest.TestCase):
    """"Lassus Trombone": Der Titel enthält ein Instrument und steht über der echten Bezeichnung."""

    @staticmethod
    def page(label, index):
        x, label_words = 100, []
        for w in label.split():  # Wörter einer Bezeichnung mit kleinem Abstand: eine Phrase
            label_words.append((w, x, 110, 32))
            x += 20 * len(w) + 20
        return PageScan(analyze_words(words(
            ("Lassus", 700, 40, 55), ("Trombone", 850, 40, 55),
            *label_words,
            ("HENRY", 1500, 100, 28), ("FILLMORE", 1650, 100, 28),
        )), page_index=index)

    def test_title_is_not_a_part(self):
        labels = ["Oboe", "Bassoon", "1st Trombone", "Tenor Saxophone"]
        scans = [self.page(label, i) for i, label in enumerate(labels)]
        self.assertEqual(scans[0].label.instrument, "Posaune")  # ohne Korrektur: Titel gewinnt
        title = title_read_as_label(scans)
        self.assertEqual(title, "Lassus Trombone")
        fixed = drop_title_labels(scans, title)
        self.assertEqual([s.label.instrument for s in fixed], ["Oboe", "Fagott", "Posaune", "Tenorsaxophon"])
        self.assertEqual(fixed[2].label.voice, "1")  # "1st Trombone" bleibt die Posaunenstimme
        self.assertEqual(document_title(fixed, fallback="x"), "Lassus Trombone")

    def test_plain_titles_untouched(self):
        scans = [PageScan(analyze_words(words(("Abendrot", 700, 40, 55), ("Oboe", 100, 110, 32))))]
        self.assertEqual(title_read_as_label(scans), "")
        self.assertIs(drop_title_labels(scans, "Abendrot")[0], scans[0])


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


class EnglishScanTests(unittest.TestCase):
    """Bugler's Holiday: englische Bezeichnungen, mehrseitige Stimmen mit "- 2" in der Kopfzeile."""

    def test_parts_of_whole_document(self):
        data = json.loads((FIXTURE.parent / "bugler_header_words.json").read_text(encoding="utf-8"))
        scans = [PageScan(analyze_words([OcrWord(*w) for w in ws]), page_index=i) for i, ws in enumerate(data.values())]
        title = document_title(scans, fallback="x")
        self.assertEqual(title, "Bugler’s Holiday")
        analyses, parts = build_parts(scans, title)
        actual = [(p.name[len(title) + 3 :], [i + 1 for i in p.pages]) for p in parts]
        expected = [
            ("Solo-Kornett in B - 1. Stimme", [1, 2, 3]),
            ("Solo-Kornett in B - 2. Stimme", [4, 5, 6]),
            ("Solo-Kornett in B - 3. Stimme", [7, 8, 9]),
            ("Piccolo in C", [10]),
            ("Oboe - 1. Stimme", [11]),
            ("Oboe - 2. Stimme", [12]),
            ("Flöte in C - 1. Stimme", [13]),
            ("Flöte in C - 1. Stimme (2)", [14]),
            ("Flöte in C - 1. Stimme (3)", [15]),
            ("Flöte in C - 2. Stimme", [16]),
            ("Flöte in C - 2. Stimme (2)", [17]),
            ("Flöte in C - 2. Stimme (3)", [18]),
            ("Klarinette in B - 1. Stimme", [19, 20]),
            ("Klarinette in B - 1. Stimme (2)", [21, 22]),
            ("Klarinette in B - 2. Stimme", [23, 24]),
            ("Klarinette in B - 2. Stimme (2)", [25, 26]),
            ("Klarinette in B - 2. Stimme (3)", [27, 28]),
            ("Klarinette in B - 3. Stimme", [29, 30]),
            ("Klarinette in B - 3. Stimme (2)", [31, 32]),
            ("Klarinette in B - 3. Stimme (3)", [33, 34]),
            ("Altklarinette in Es", [35, 36]),
            ("Bassklarinette in B", [37, 38]),
            ("Bassklarinette in B (2)", [39, 40]),
            ("Fagott - 1. Stimme", [41, 42]),
            ("Fagott - 2. Stimme", [43, 44]),
            ("Altsaxophon in Es - 1. Stimme", [45, 46]),
            ("Altsaxophon in Es - 1. Stimme (2)", [47, 48]),
            ("Altsaxophon in Es - 2. Stimme", [49, 50]),
            ("Altsaxophon in Es - 2. Stimme (2)", [51, 52]),
            ("Tenorsaxophon in B", [53, 54]),
            ("Tenorsaxophon in B (2)", [55, 56]),
            ("Baritonsaxophon in Es", [57, 58]),
            ("Trompete in B - 1.+2. Stimme", [59]),
            ("Trompete in B - 1.+2. Stimme (2)", [60]),
            ("Trompete in B - 1.+2. Stimme (3)", [61]),
            ("Trompete in B - 1.+2. Stimme (4)", [62]),
            ("Horn in F - 1. Stimme", [63, 64]),
            ("Horn in F - 2. Stimme", [65]),
            ("Horn in F - 4. Stimme", [66]),
            ("Bariton", [67, 68]),
            ("Bariton (2)", [69, 70]),
            ("Bariton (Violinschlüssel)", [71, 72]),
            ("Posaune - 1. Stimme", [73]),
            ("Posaune - 1. Stimme (2)", [74]),
            ("Posaune - 2. Stimme", [75]),
            ("Posaune - 2. Stimme (2)", [76]),
            ("Posaune - 3. Stimme", [77]),
            ("Posaune - 3. Stimme (2)", [78]),
            ("Tuba", [79, 80]),
            ("Tuba (2)", [81, 82]),
            ("Tuba in B (Violinschlüssel)", [83, 84]),
            ("Tuba in B (Violinschlüssel) (2)", [85, 86]),
            ("Tuba (3)", [87, 88]),
            ("Tuba (4)", [89, 90]),
            ("Kontrabass", [91, 92]),
            ("Schlagzeug", [93, 94]),
            ("Schlagzeug (2)", [95, 96]),
            ("Schlagzeug (3)", [97, 98]),
        ]
        self.assertEqual(actual, expected)
        # "4th Horn in F - 2" folgt auf "2nd HORN in F": Seite 2 ohne passende erste Seite.
        self.assertEqual([a.page_number for a in analyses if a.needs_review], [66])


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
        for number, item in enumerate(scans):
            item.page_index = number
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

    def test_export_root_per_piece(self):
        self.assertEqual(export_root("out", "Mein Heimatland", True), Path("out") / "Mein Heimatland")
        self.assertEqual(export_root("out", "Mein Heimatland", False), Path("out"))
        self.assertEqual(export_root("out", 'A/B: "C"?', True), Path("out") / "AB C")

    def test_find_pdfs_in_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "sub").mkdir()
            for name in ["b.pdf", "A.PDF", "notiz.txt", "sub/c.pdf"]:
                (root / name).write_bytes(b"")
            self.assertEqual([p.name for p in find_pdfs(root, recursive=False)], ["A.PDF", "b.pdf"])
            self.assertEqual([p.name for p in find_pdfs(root, recursive=True)], ["A.PDF", "b.pdf", "c.pdf"])

    def test_build_output_name(self):
        self.assertEqual(build_output_name("", "", ""), "Unbekanntes Werk - Unbekannt")
        self.assertEqual(build_output_name("Abendrot", "Horn in F", "1+2"), "Abendrot - Horn in F - 1.+2. Stimme")


if __name__ == "__main__":
    unittest.main()
