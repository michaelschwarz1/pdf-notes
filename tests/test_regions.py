"""Mehrere Stimmen auf einer Seite (Marschbuch-Format, 2x2 auf Querformat)."""

import json
import unittest
from pathlib import Path

from pdf_notes.layout import analyze_words
from pdf_notes.ocr import OcrWord
from pdf_notes.regions import find_regions

FIXTURE = Path(__file__).parent / "fixtures" / "kingsize_full_words.json"


def word(text, x, y, height=14, conf=92):
    return OcrWord(text, x, y, x + 8 * len(text), y + height, conf)


class SyntheticGridTests(unittest.TestCase):
    def grid_words(self, noise_between_columns=False):
        words = []
        for (x, y), label in zip([(0, 0), (500, 0), (0, 380), (500, 380)],
                                 ["1st Bb Clarinet", "3rd Bb Clarinet", "2nd Bb Clarinet", "Basses"]):
            words += [word("KING", x + 180, y + 40), word("-", x + 220, y + 40), word("SIZE", x + 235, y + 40)]
            x_word = x + 30
            for text in label.split():  # Wortabstand wie gedruckt: knapp eine Zeichenbreite
                words.append(word(text, x_word, y + 60, 10))
                x_word += 8 * len(text) + 6
            words += [word("Copyright", x + 60, y + 350, 8), word("Rubank", x + 150, y + 350, 8)]
        if noise_between_columns:  # Notenrauschen, das wie eine Bezeichnung aussieht
            words += [word("Bas", 470, 90, 10), word("es", 500, 90, 10)]
        return words

    def test_two_by_two(self):
        for noise in (False, True):
            regions = find_regions(self.grid_words(noise), 1000, 760)
            self.assertEqual([r.name for r in regions], ["oben links", "oben rechts", "unten links", "unten rechts"])
            # Zusammen decken die Felder die ganze Seite ab – beim Export geht nichts verloren.
            self.assertEqual(sum((r.x1 - r.x0) * (r.y1 - r.y0) for r in regions), 1000 * 760)
            # Die Fußzeile der oberen Stimme gehört zur oberen Stimme.
            footer = [w for w in self.grid_words() if w.text == "Copyright"][0]
            self.assertTrue(regions[0].contains(footer))

    def test_labels_land_in_their_region(self):
        words = self.grid_words()
        for region, voice in zip(find_regions(words, 1000, 760), ["1", "3", "2", ""]):
            label = analyze_words([w for w in words if region.contains(w)]).label
            self.assertEqual(label.voice, voice, region.name)

    def test_single_part_page_is_not_split(self):
        words = [word("Mein", 300, 40, 30), word("Heimatland", 380, 40, 30),
                 word("1.", 20, 60), word("Klarinette", 40, 60), word("von", 700, 60), word("Sepp", 740, 60)]
        self.assertEqual(find_regions(words, 1000, 760), [])


class KingSizeTests(unittest.TestCase):
    def test_real_pages(self):
        data = json.loads(FIXTURE.read_text(encoding="utf-8"))
        expected = {
            "3": ["Klarinette 1", "Klarinette 3", "Klarinette 2", "Bass "],
            "7": ["Horn 1+2", "Horn 1+2", "Horn 3+4", "Horn 3+4"],
        }
        for page, names in expected.items():
            words = [OcrWord(*w) for w in data[page]["words"]]
            regions = find_regions(words, data[page]["width"], data[page]["height"])
            self.assertEqual(len(regions), 4, page)
            labels = [analyze_words([w for w in words if r.contains(w)]).label for r in regions]
            self.assertEqual([f"{l.instrument} {l.voice}" for l in labels], names, page)


if __name__ == "__main__":
    unittest.main()
