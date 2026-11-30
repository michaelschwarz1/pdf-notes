import os
import unittest
from pathlib import Path
from unittest import mock

from pdf_notes import dienst, lizenz


class LizenzTests(unittest.TestCase):
    def test_lizenzdatei_ist_die_agpl(self):
        datei = lizenz.lizenzdatei()
        self.assertIsNotNone(datei)
        self.assertIn("GNU AFFERO GENERAL PUBLIC LICENSE", lizenz.lizenztext())

    def test_lizenzdatei_im_bundle_hat_vorrang(self):
        with mock.patch.object(lizenz.sys, "_MEIPASS", str(Path(__file__).parent), create=True), \
                mock.patch.object(Path, "is_file", lambda p: p.parent == Path(__file__).parent):
            self.assertEqual(lizenz.lizenzdatei(), Path(__file__).parent / "LICENSE")

    def test_ohne_datei_verweis_auf_quellcode(self):
        with mock.patch.object(lizenz, "lizenzdatei", return_value=None):
            text = lizenz.lizenztext()
        self.assertIn(lizenz.QUELLTEXT_STANDARD, text)
        self.assertIn("gnu.org/licenses/agpl-3.0", text)

    def test_quelltext_ueberschreibbar(self):
        with mock.patch.dict(os.environ, {"PDF_NOTES_QUELLTEXT": "https://example.org/fork"}):
            self.assertEqual(lizenz.quelltext(), "https://example.org/fork")
            self.assertEqual(dienst.quelle()["quelltext"], "https://example.org/fork")

    def test_hinweis_und_fremdkomponenten(self):
        self.assertIn("Affero", lizenz.hinweistext())
        self.assertIn("Gewährleistung", lizenz.hinweistext())
        text = lizenz.fremdkomponenten_text()
        for name in ("PyMuPDF", "Tesseract", "x265"):
            self.assertIn(name, text)

    def test_spec_packt_lizenz_in_die_exe(self):
        spec = (Path(__file__).parent.parent / "packaging" / "PDF-Notes.spec").read_text(encoding="utf-8")
        self.assertIn('os.path.join(ROOT, "LICENSE")', spec)


if __name__ == "__main__":
    unittest.main()
