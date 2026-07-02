import unittest

from pdf_notes.core import RuleBasedExtractor, build_output_name


class CoreTests(unittest.TestCase):
    def test_extracts_title_instrument_and_voice(self) -> None:
        text = "Böhmischer Traum\nTrompete\n1. Stimme\n"
        analysis = RuleBasedExtractor().analyze_text(text)

        self.assertEqual(analysis.title, "Böhmischer Traum")
        self.assertEqual(analysis.instrument, "Trompete")
        self.assertEqual(analysis.voice, "1. Stimme")
        self.assertEqual(analysis.output_name, "Böhmischer Traum - Trompete - 1. Stimme")

    def test_build_output_name_falls_back_for_missing_data(self) -> None:
        self.assertEqual(build_output_name("", "", ""), "Unbekanntes Werk - Unbekannt - Unbekannt")

    def test_extracts_title_instrument_and_voice_from_noisy_text(self) -> None:
        text = "Böhmischer Traum\nTrompete\n1. Stimme\nSeite 1\n"
        analysis = RuleBasedExtractor().analyze_text(text)

        self.assertEqual(analysis.title, "Böhmischer Traum")
        self.assertEqual(analysis.instrument, "Trompete")
        self.assertEqual(analysis.voice, "1. Stimme")
        self.assertEqual(analysis.output_name, "Böhmischer Traum - Trompete - 1. Stimme")

    def test_detects_instrument_without_a_hardcoded_match(self) -> None:
        text = "Mein Heimatland\nHarfe\n2. Stimme\n"
        analysis = RuleBasedExtractor().analyze_text(text)

        self.assertEqual(analysis.instrument, "Harfe")
        self.assertEqual(analysis.output_name, "Mein Heimatland - Harfe - 2. Stimme")

    def test_normalizes_flugelhorn_variants(self) -> None:
        for variant in ["Flugelhorn", "Fligelhorn", "Fluegelhorn", "Flügelhorn"]:
            text = f"Abendrot Polka\n{variant} 1\n"
            analysis = RuleBasedExtractor().analyze_text(text, default_title="Abendrot Polka")
            self.assertEqual(analysis.instrument, "Flügelhorn 1")
            self.assertEqual(analysis.output_name, "Abendrot Polka - Flügelhorn 1 - Unbekannt")

    def test_uses_filename_as_title_when_no_title_found(self) -> None:
        text = "\nFlügelhorn 1\n"
        analysis = RuleBasedExtractor().analyze_text(text, default_title="Abendrot Polka")

        self.assertEqual(analysis.title, "Abendrot Polka")
        self.assertEqual(analysis.instrument, "Flügelhorn 1")
        self.assertEqual(analysis.output_name, "Abendrot Polka - Flügelhorn 1 - Unbekannt")


if __name__ == "__main__":
    unittest.main()
