"""Aus Korrekturen lernen: Stück-Korrekturen, gelernte Schreibweisen, Testfälle."""

import tempfile
import unittest
from pathlib import Path

from pdf_notes import instruments
from pdf_notes.core import CONTINUATION, DocumentResult, PageDecision, PageScan, classify_pages
from pdf_notes.instruments import PartLabel, parse_part_label
from pdf_notes.layout import analyze_words
from pdf_notes.memory import CorrectionMemory
from pdf_notes.ocr import OcrWord
from pdf_notes.sources import Source


def result_with_headers(headers, key="abc"):
    scans = []
    for index, words in enumerate(headers):
        scans.append(PageScan(analyze_words([OcrWord(t, x, 10, x + 10 * len(t), 30, 90) for t, x in words]),
                              page_index=index))
    return DocumentResult(Source([Path("stueck.pdf")], "stueck"), scans, "Polka", classify_pages(scans, "Polka"),
                          content_key=key)


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.aliases_before = list(instruments.ALIASES)
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "corrections.json"

    def tearDown(self):
        instruments.ALIASES[:] = self.aliases_before  # gelernte Schreibweisen nicht in andere Tests tragen
        instruments.find_instrument.cache_clear()
        self.tmp.cleanup()

    def test_corrections_return_for_same_content(self):
        result = result_with_headers([[("Polka", 300), ("1.", 10), ("Flöte", 40)], [("xyz", 10)]])
        memory = CorrectionMemory(self.path)
        decision = PageDecision.manual_kind(CONTINUATION)
        result.decisions[1] = decision
        memory.remember_decision(result, 1, decision)
        memory.remember_title(result, "Polka Nr. 5")

        fresh = result_with_headers([[("Polka", 300), ("1.", 10), ("Flöte", 40)], [("xyz", 10)]])
        restored = CorrectionMemory(self.path).apply(fresh)  # neu geladen: auf Platte gespeichert
        self.assertEqual(restored, 2)
        self.assertEqual(fresh.title, "Polka Nr. 5")
        self.assertEqual((fresh.decisions[1].kind, fresh.decisions[1].manual), (CONTINUATION, True))

        other = result_with_headers([[("Polka", 300)]], key="anderer-inhalt")
        self.assertEqual(CorrectionMemory(self.path).apply(other), 0)

    def test_learns_misread_spelling_but_not_noise(self):
        result = result_with_headers([[("B’", 10), ("BASS", 40), ("CLARINK", 100), ("1", 200)]])
        self.assertEqual(parse_part_label("B’ BASS CLARINK 1").instrument, "Bass")
        decision = PageDecision.manual_start(PartLabel("Bassklarinette", "", "B"))
        memory = CorrectionMemory(self.path)
        self.assertEqual(memory.remember_decision(result, 0, decision), "bassclarink")
        self.assertEqual(parse_part_label("B’ BASS CLARINK 1").instrument, "Bassklarinette")

        noise = result_with_headers([[("ee", 10), ("aSSa", 40), ("Ta", 100)]])
        decision = PageDecision.manual_start(PartLabel("Posaune"))
        self.assertIsNone(memory.remember_decision(noise, 0, decision))  # nichts Ähnliches: nichts lernen

    def test_cases_keep_latest_correction(self):
        result = result_with_headers([[("Tuba", 10)]])
        memory = CorrectionMemory(self.path)
        for instrument in ("Bass", "Tuba"):
            memory.remember_decision(result, 0, PageDecision.manual_start(PartLabel(instrument)))
        self.assertEqual([c["expected"]["label"]["instrument"] for c in memory.cases], ["Tuba"])

    def test_broken_file_is_ignored(self):
        self.path.write_text("kein json", encoding="utf-8")
        self.assertEqual(CorrectionMemory(self.path).cases, [])


if __name__ == "__main__":
    unittest.main()
