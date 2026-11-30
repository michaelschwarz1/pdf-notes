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


class ReleaseTests(unittest.TestCase):
    def test_version_ist_semver_und_im_paket(self):
        import pdf_notes
        from pdf_notes.version import __version__

        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")
        self.assertEqual(pdf_notes.__version__, __version__)

    def test_fremdlizenzen_aus_dem_bundle(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(lizenz.fremdlizenzen())  # ohne Bundle (Entwicklung): nichts
            (Path(tmp) / "THIRD-PARTY-LICENSES.txt").write_text("PyMuPDF: AGPL", encoding="utf-8")
            with mock.patch.object(lizenz.sys, "_MEIPASS", tmp, create=True):
                self.assertEqual(lizenz.fremdlizenzen(), "PyMuPDF: AGPL")

    def test_beispiel_pdf_fuer_den_selbsttest_wird_erkannt(self):
        import tempfile

        import build_exe
        from pdf_notes.core import extract_from_pdf

        with tempfile.TemporaryDirectory() as tmp:
            pdf = build_exe.make_sample_pdf(Path(tmp) / "Testmarsch.pdf")
            analyses = extract_from_pdf(str(pdf), export_dir=str(Path(tmp) / "out"))
        self.assertTrue(analyses)
        self.assertIn("Trompete", analyses[0].output_name)

    def test_workflow_gleicht_tag_und_version_ab(self):
        workflow = (Path(__file__).parent.parent / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("pdf_notes/version.py", workflow)
        self.assertIn("quellcode.zip", workflow)
        self.assertIn("THIRD-PARTY-LICENSES.txt", workflow)


if __name__ == "__main__":
    unittest.main()
