"""JSON-Format des Erkennungsdienstes (python -m pdf_notes.dienst)."""

import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from pdf_notes.core import DocumentResult, PageScan, classify_pages, document_title
from pdf_notes.dienst import LIZENZ, QUELLTEXT_STANDARD, _Handler, ergebnis_als_dict, quelle
from pdf_notes.layout import analyze_words
from pdf_notes.ocr import OcrWord
from pdf_notes.sources import Source

FIXTURES = Path(__file__).parent / "fixtures"


def abendrot() -> DocumentResult:
    data = json.loads((FIXTURES / "header_words.json").read_text(encoding="utf-8"))
    keys = [k for k in data if k.startswith("Aben")]
    scans = [PageScan(analyze_words([OcrWord(*w) for w in data[k]]), page_index=i) for i, k in enumerate(keys)]
    title = document_title(scans, "Abendrot Polka")
    return DocumentResult(Source.from_path("Abendrot.pdf"), scans, title, classify_pages(scans, title))


class FormatTests(unittest.TestCase):
    def setUp(self):
        self.result = abendrot()
        seiten = [{"breite": 595.0, "hoehe": 842.0}] * len(self.result.scans)
        self.daten = ergebnis_als_dict(self.result, seiten)

    def test_kopf_und_einheiten(self):
        d = self.daten
        self.assertEqual(d["format"], 1)
        self.assertEqual(d["titel"], "Abendrot")
        self.assertEqual(len(d["einheiten"]), len(self.result.scans))
        json.dumps(d)  # muss serialisierbar sein

    def test_stimme_mit_nummer_und_stimmung(self):
        einheit = next(e for e in self.daten["einheiten"] if e["stimme"] and e["stimme"]["nummern"] == [1]
                       and e["stimme"]["instrument"] == "Klarinette")
        self.assertEqual(einheit["art"], "stimme")
        self.assertEqual(einheit["stimme"]["stimmung"], "B")
        self.assertIsNone(einheit["bereich"])
        self.assertIn(einheit["drehung"], (0, 90, 180, 270))

    def test_kopien_tragen_exemplar_nummer(self):
        floeten = [e for e in self.daten["einheiten"] if e["stimme"] and e["stimme"]["instrument"] == "Flöte"]
        self.assertGreater(len(floeten), 1)
        self.assertEqual([e["exemplar"] for e in floeten], list(range(1, len(floeten) + 1)))

    def test_bereich_in_anteilen_der_seite(self):
        scan = self.result.scans[0]
        scan.clip, scan.region = (0.0, 421.0, 297.5, 842.0), "unten links"
        d = ergebnis_als_dict(self.result, [{"breite": 595.0, "hoehe": 842.0}] * len(self.result.scans))
        self.assertEqual(d["einheiten"][0]["bereich"], {"x0": 0.0, "y0": 0.5, "x1": 0.5, "y1": 1.0})
        self.assertEqual(d["einheiten"][0]["bereichName"], "unten links")


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.basis = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def _status(self, pfad, daten=None):
        try:
            with urllib.request.urlopen(urllib.request.Request(self.basis + pfad, data=daten)) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_nennt_lizenz_und_quellcode(self):
        with urllib.request.urlopen(self.basis + "/quelle") as r:
            daten = json.loads(r.read())
        self.assertEqual(daten, {"lizenz": "AGPL-3.0-or-later", "quelltext": QUELLTEXT_STANDARD})

    def test_lehnt_falsche_eingaben_ab(self):
        self.assertEqual(self._status("/analyse", b"kein pdf"), 415)
        self.assertEqual(self._status("/unbekannt", b"%PDF-"), 404)
        self.assertEqual(self._status("/unbekannt"), 404)


class QuelleTests(unittest.TestCase):
    def test_quelle_aus_umgebung(self):
        alt = os.environ.get("PDF_NOTES_QUELLTEXT")
        os.environ["PDF_NOTES_QUELLTEXT"] = "https://example.org/fork"
        try:
            self.assertEqual(quelle(), {"lizenz": LIZENZ, "quelltext": "https://example.org/fork"})
        finally:
            if alt is None:
                del os.environ["PDF_NOTES_QUELLTEXT"]
            else:
                os.environ["PDF_NOTES_QUELLTEXT"] = alt
