"""Laufende Kopfzeilen ("Titel / Stimme"), Schriftgrößen beim Gruppieren und Titel aus dem Dateinamen.

Vorbild: "Der Lindenbaum" – A3-Scans mit kleiner, oft falsch gelesener Bezeichnung neben großem Titel
und sauber gedruckter Kopfzeile "Der Lindenbaum / 1. Horn in F" auf den Folgeseiten.
"""

import unittest

from pdf_notes.core import CONTINUATION, START, PageScan, classify_pages, document_title
from pdf_notes.layout import analyze_words, group_phrases, running_header_label, split_running_header
from pdf_notes.ocr import OcrWord


def word(text, x, y, height, conf=92):
    return OcrWord(text, x, y, x + 0.55 * height * len(text), y + height, conf)


def line(text, x, y, height, conf=92):
    words, cursor = [], x
    for part in text.split():
        w = word(part, cursor, y, height, conf)
        words.append(w)
        cursor = w.x1 + 0.3 * height
    return words


BIG_TITLE = line("Der Lindenbaum", 134, 30, 35)
CREDITS = line("Musik: Franz Schubert", 468, 70, 7.7)


def page(*lines, index=0):
    return PageScan(analyze_words([w for ws in lines for w in ws]), page_index=index)


class RunningHeaderTests(unittest.TestCase):
    def test_title_slash_part(self):
        self.assertEqual(split_running_header("Der Lindenbaum / 1. Horn in F")[0], "Der Lindenbaum")
        label = running_header_label("Der Lindenbaum:/ 1. Posaune in C")
        self.assertEqual((label.instrument, label.voice, label.tuning), ("Posaune", "1", "C"))

    def test_slash_tuning_is_no_running_header(self):
        self.assertIsNone(split_running_header("1. Baß / Es"))  # Bezeichnung mit Stimmung
        self.assertIsNone(split_running_header("Der Lindenbaum / Musik"))  # rechts keine Stimme

    def test_header_gives_label_and_title(self):
        info = analyze_words(line("Der Lindenbaum / 1. Horn in F", 830, 39, 7.2) + BIG_TITLE)
        self.assertEqual((info.label.instrument, info.label.tuning), ("Horn", "F"))
        self.assertEqual(info.running_title, "Der Lindenbaum")


class GroupingTests(unittest.TestCase):
    def test_small_label_does_not_join_big_title(self):
        texts = [p.text for p in group_phrases(line("1. Posaune in C", 34, 41, 9.6) + BIG_TITLE)]
        self.assertIn("1. Posaune in C", texts)
        self.assertIn("Der Lindenbaum", texts)

    def test_same_size_words_still_join(self):
        texts = [p.text for p in group_phrases(line("Klarinette in Bb 2", 30, 40, 10))]
        self.assertEqual(texts, ["Klarinette in Bb 2"])


class TitleTests(unittest.TestCase):
    def test_filename_with_instrument_suffix_loses_to_title(self):
        scans = [page(line("Der Lindenbaum / 1. Horn in F", 830, 39, 7.2), BIG_TITLE, CREDITS, index=i)
                 for i in range(3)]
        self.assertEqual(document_title(scans, fallback="Der Lindenbaum_Horn"), "Der Lindenbaum")

    def test_spaced_spelling_wins(self):
        scans = [page(line(text, 830, 39, 7.2), index=i) for i, text in enumerate(
            ["DerLindenbaum / 1. Flöte", "DerLindenbaum / 1. Flöte", "Der Lindenbaum / Oboe"])]
        self.assertEqual(document_title(scans, fallback="x"), "Der Lindenbaum")


class ContinuationTests(unittest.TestCase):
    def test_running_header_page_continues_and_title_page_is_copy(self):
        first = page(line("Drums", 30, 38, 13), BIG_TITLE, CREDITS, index=0)
        follow = page(line("Der Lindenbaum / Drums", 240, 39, 7.4),
                      line("Der Lindenbaum / Drums", 837, 41, 7.6), index=1)
        copy = page(line("Drums", 30, 38, 13), BIG_TITLE, CREDITS, index=2)
        kinds = [d.kind for d in classify_pages([first, follow, copy], "Der Lindenbaum")]
        self.assertEqual(kinds, [START, CONTINUATION, START])


if __name__ == "__main__":
    unittest.main()
