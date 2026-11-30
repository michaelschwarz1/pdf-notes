"""Mehrseitige Stimmen vs. Kopien: Folgeseiten landen in derselben PDF, Kopien bleiben eigene Dateien."""

import json
import unittest
from pathlib import Path

from pdf_notes.core import PageScan, build_parts, document_title
from pdf_notes.instruments import parse_part_label
from pdf_notes.layout import HeaderInfo, Phrase, analyze_words
from pdf_notes.ocr import OcrWord

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name):
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return [PageScan(analyze_words([OcrWord(*w) for w in data[str(i + 1)]]), page_index=i) for i in range(len(data))]


def multi_page_parts(scans, fallback):
    title = document_title(scans, fallback)
    _, parts = build_parts(scans, title)
    return title, parts, {p.name[len(title) + 3 :]: [i + 1 for i in p.pages] for p in parts if len(p.pages) > 1}


class RealScoreTests(unittest.TestCase):
    def test_lion_king_pages_repeat_instrument_but_not_title(self):
        title, parts, multi = multi_page_parts(load_fixture("lionking_header_words.json"), "The Lion King")
        self.assertEqual(title, "The Lion King")
        self.assertEqual(len(parts), 27)  # 54 Seiten, fast alle Stimmen zweiseitig
        expected = {
            "Oboe": [1, 2],
            "Klarinette in B - 1. Stimme": [7, 8],
            "Klarinette in B - 3. Stimme": [11, 12],  # Seite 12: OCR liest "3" als "9"
            "Fagott": [15, 16],  # Seite 16 enthält Stichnote "Play Tuba"
            "Horn in F": [29, 30, 31, 32],
            "Bariton (Bassschlüssel)": [35, 36],  # "BARITONE B.C,"
            "Bariton (Violinschlüssel)": [37, 38],
            "Tuba": [41, 42, 43, 44],
            "Mallets": [45, 46],  # "MALLET PERCUSSION"
        }
        for name, pages in expected.items():
            self.assertEqual(multi.get(name), pages, name)

    def test_copies_with_decorative_title_stay_separate(self):
        # Böhmische Liebe: verzierter Titel, den die OCR jedes Mal anders liest; Komponist klar gedruckt.
        title, parts, multi = multi_page_parts(load_fixture("boehmische_liebe_header_words.json"), "Böhmische Liebe")
        self.assertEqual(title, "Böhmische Liebe")  # nicht der Komponist "Mathias Rauch"
        self.assertEqual(multi, {})
        self.assertEqual(len(parts), 62)

    def test_copies_in_german_editions_stay_separate(self):
        data = json.loads((FIXTURES / "header_words.json").read_text(encoding="utf-8"))
        for prefix, fallback in [("Aben", "Abendrot Polka"), ("Mein", "Mein Heimadland")]:
            keys = [k for k in data if k.startswith(prefix)]
            scans = [PageScan(analyze_words([OcrWord(*w) for w in data[k]]), page_index=i) for i, k in enumerate(keys)]
            _, parts, multi = multi_page_parts(scans, fallback)
            self.assertEqual(multi, {}, prefix)
            self.assertEqual(len(parts), len(scans), prefix)


def scan(title="", label_text=None, composer="", extra=()):
    phrases = []
    info = HeaderInfo(phrases=phrases, title=title, composer=composer)
    if label_text:
        info.label = parse_part_label(label_text)
    for text in extra:
        phrases.append(Phrase([OcrWord(text, 0, 0, 10 * len(text), 20, 95)]))
    return PageScan(info)


class RuleTests(unittest.TestCase):
    def names(self, scans, title="Polka"):
        _, parts = build_parts(scans, title)
        return [(p.name[len(title) + 3 :], [i + 1 for i in p.pages]) for p in parts]

    def test_same_label_without_title_is_continuation(self):
        scans = [scan("Polka", "Bb TRUMPET 1"), scan("", "Bb TRUMPET 1"), scan("Polka", "Bb TRUMPET 2")]
        self.assertEqual(self.names(scans), [("Trompete in B - 1. Stimme", [1, 2]), ("Trompete in B - 2. Stimme", [3])])

    def test_same_label_with_title_is_copy(self):
        scans = [scan("Polka", "1. Flöte"), scan("Polka", "1. Flöte")]
        self.assertEqual(self.names(scans), [("Flöte - 1. Stimme", [1]), ("Flöte - 1. Stimme (2)", [2])])

    def test_credit_line_marks_copy_even_without_title(self):
        scans = [scan("Polka", "1. Flöte"), scan("", "1. Flöte", extra=["Musik: Josef Poncar"])]
        self.assertEqual(len(self.names(scans)), 2)

    def test_different_label_without_title_is_flagged(self):
        scans = [scan("Polka", "1. Flöte"), scan("", "Oboe")]
        analyses, _ = build_parts(scans, "Polka")
        self.assertTrue(analyses[1].needs_review)


class ParserTests(unittest.TestCase):
    def test_clef_glyphs(self):
        cases = {
            "Ist BARITONE 9:": ("Bariton (Bassschlüssel)", "1"),
            "Ist Bb BARITONE 6": ("Bariton in B (Violinschlüssel)", "1"),
            "Ist B> TROMBONE &": ("Posaune in B (Violinschlüssel)", "1"),
            "Ist TROMBONE 9 |": ("Posaune (Bassschlüssel)", "1"),
            "B’ CLARINET 9": ("Klarinette in B", ""),  # "9" bei der Klarinette: falsch gelesene 3
            "BARITONE B.C,": ("Bariton (Bassschlüssel)", ""),
        }
        for text, (display, voice) in cases.items():
            label = parse_part_label(text)
            self.assertEqual((label.display_instrument, label.voice), (display, voice), text)

    def test_header_label_wins_over_cue_further_down(self):
        words = [
            OcrWord("BASSOON", 100, 50, 300, 90, 95),
            OcrWord("Play", 400, 400, 460, 430, 90), OcrWord("Tuba", 470, 400, 540, 430, 95),
        ]
        self.assertEqual(analyze_words(words).label.instrument, "Fagott")


if __name__ == "__main__":
    unittest.main()
