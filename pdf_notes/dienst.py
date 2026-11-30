"""Erkennung als Dienst ohne Oberfläche, z. B. für Capellio.

Nimmt eine PDF entgegen und liefert die Analyse als JSON: Titel, Komponist und je Einheit
(ganze Seite oder Bereich einer Seite) die erkannte Stimme, Art und Sicherheit. Exportiert wird
nichts; das Zerlegen übernimmt der Aufrufer.

    python -m pdf_notes.dienst datei.pdf          # Ergebnis auf der Standardausgabe
    python -m pdf_notes.dienst --port 8000        # HTTP: POST /analyse (Body = PDF), GET /gesundheit, GET /quelle

Der HTTP-Teil nutzt nur die Standardbibliothek und ist für ein internes Netz gedacht (Docker),
nicht für das offene Internet.

Lizenz: AGPL-3.0-or-later (siehe LICENSE). Wer den Dienst über ein Netzwerk anbietet, nennt den
Nutzern den Quellcode; der Dienst liefert die Adresse unter GET /quelle und in jeder Antwort mit.
Wer ihn verändert betreibt, setzt PDF_NOTES_QUELLTEXT auf die Adresse seines geänderten Quellcodes.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional

from .core import CONTINUATION, IGNORE, REVIEW_THRESHOLD, ROSTER, DocumentResult, analyze_pdf
from .fitzlock import FITZ_LOCK
from .instruments import PartLabel
from .ocr import configure_ocr

log = logging.getLogger(__name__)

FORMAT_VERSION = 1
LIZENZ = "AGPL-3.0-or-later"
QUELLTEXT_STANDARD = "https://github.com/michaelschwarz1/pdf-notes"
MAX_BYTES = 100 * 1024 * 1024
# OCR belegt viele Kerne; mehrere Analysen gleichzeitig machen jede nur langsamer.
_ANALYSE_SPERRE = threading.Semaphore(int(os.environ.get("PDF_NOTES_PARALLEL", "1")))

_SCHLUESSEL = {"Violinschlüssel": "violin", "Bassschlüssel": "bass"}
_ART = {CONTINUATION: "folgeseite", ROSTER: "besetzungsliste", IGNORE: "ignoriert"}


def _stimme(label: Optional[PartLabel]) -> Optional[Dict[str, Any]]:
    if label is None:
        return None
    return {
        "text": label.text,
        "instrument": label.instrument,
        "nummern": [int(v) for v in label.voice.split("+") if v.isdigit()],
        "stimmung": label.tuning or None,
        "schluessel": _SCHLUESSEL.get(label.clef),
        "solo": label.solo,
    }


def ergebnis_als_dict(result: DocumentResult, seiten: List[Dict[str, float]]) -> Dict[str, Any]:
    """Wandelt die Analyse in das JSON-Format des Dienstes.

    ``seiten``: Breite und Höhe jeder Seite in Punkt (wie angezeigt, also nach /Rotate).
    """
    einheiten = []
    analysen, _ = result.assemble()  # je Einheit eine Analyse, u. a. mit der Exemplar-Nummer
    for scan, entscheidung, analyse in zip(result.scans, result.decisions, analysen):
        groesse = seiten[scan.page_index]
        bereich = None
        if scan.clip:
            x0, y0, x1, y1 = scan.clip
            # Anteile der angezeigten Seite, Ursprung oben links
            bereich = {
                "x0": round(x0 / groesse["breite"], 4),
                "y0": round(y0 / groesse["hoehe"], 4),
                "x1": round(x1 / groesse["breite"], 4),
                "y1": round(y1 / groesse["hoehe"], 4),
            }
        if entscheidung.kind in _ART:
            art = _ART[entscheidung.kind]
        else:
            art = "stimme" if entscheidung.label else "unbekannt"
        einheiten.append({
            "seite": scan.page_index + 1,
            "bereich": bereich,
            "bereichName": scan.region or None,
            "drehung": scan.rotation,
            "art": art,
            "stimme": _stimme(entscheidung.label) if art == "stimme" else None,
            # 2, 3 … = weitere Kopie derselben Stimme (gleiche Notation); Folgeseiten erben die Nummer
            "exemplar": analyse.copy_number,
            "sicherheit": round(entscheidung.confidence, 2),
            "pruefen": entscheidung.confidence < REVIEW_THRESHOLD,
        })
    return {
        "format": FORMAT_VERSION,
        "titel": result.title or None,
        "komponist": result.composer or None,
        "seitenzahl": len(seiten),
        "einheiten": einheiten,
        **quelle(),
    }


def quelle() -> Dict[str, str]:
    """Lizenz und Adresse des Quellcodes (AGPL § 13: Nutzer im Netzwerk erfahren, wo er liegt)."""
    return {"lizenz": LIZENZ, "quelltext": os.environ.get("PDF_NOTES_QUELLTEXT") or QUELLTEXT_STANDARD}


def analysieren(pfad: str | Path, ganze_seiten: bool = False) -> Dict[str, Any]:
    """Analysiert eine PDF-Datei und liefert das Ergebnis als JSON-fähiges dict."""
    import fitz

    with _ANALYSE_SPERRE:
        result = analyze_pdf(pfad, full_pages=ganze_seiten)
    with FITZ_LOCK, fitz.open(pfad) as dokument:
        seiten = [{"breite": seite.rect.width, "hoehe": seite.rect.height} for seite in dokument]
    return ergebnis_als_dict(result, seiten)


class _Handler(BaseHTTPRequestHandler):
    server_version = "pdf-notes"

    def _antwort(self, status: int, daten: Dict[str, Any]) -> None:
        body = json.dumps(daten, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 (Name von http.server vorgegeben)
        if self.path == "/quelle":
            return self._antwort(200, quelle())
        if self.path != "/gesundheit":
            return self._antwort(404, {"fehler": "Nicht gefunden"})
        ocr = configure_ocr()
        ok = bool(ocr.binary and ocr.languages)
        self._antwort(200 if ok else 503, {
            "ok": ok, "sprachen": ocr.languages, "hinweis": ocr.warning, **quelle(),
        })

    def do_POST(self) -> None:  # noqa: N802
        pfad, _, abfrage = self.path.partition("?")
        if pfad != "/analyse":
            return self._antwort(404, {"fehler": "Nicht gefunden"})
        laenge = int(self.headers.get("Content-Length") or 0)
        if not 0 < laenge <= MAX_BYTES:
            return self._antwort(413 if laenge else 400, {"fehler": "PDF fehlt oder ist zu groß"})
        daten = self.rfile.read(laenge)
        if not daten.startswith(b"%PDF-"):
            return self._antwort(415, {"fehler": "Keine PDF"})
        datei = tempfile.NamedTemporaryFile(suffix=".pdf", delete=False)
        try:
            datei.write(daten)
            datei.close()
            ergebnis = analysieren(datei.name, ganze_seiten="ganzeSeiten=1" in abfrage.split("&"))
        except Exception as exc:  # eine kaputte Datei darf den Dienst nicht beenden
            log.exception("Analyse fehlgeschlagen")
            return self._antwort(422, {"fehler": f"Analyse fehlgeschlagen: {exc}"})
        finally:
            os.unlink(datei.name)
        self._antwort(200, ergebnis)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        log.info("%s %s", self.address_string(), format % args)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pdf_notes.dienst", description=__doc__.split("\n\n")[0])
    parser.add_argument("datei", nargs="?", help="PDF analysieren und JSON ausgeben")
    parser.add_argument("--port", type=int, help="als HTTP-Dienst auf diesem Port starten")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--ganze-seiten", action="store_true", help="auch Stimmen untereinander finden (langsamer)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if args.datei:
        sys.stdout.reconfigure(encoding="utf-8")  # Windows-Konsole wäre sonst cp1252
        json.dump(analysieren(args.datei, args.ganze_seiten), sys.stdout, ensure_ascii=False, indent=2)
        print()
        return 0
    if args.port:
        hinweis = configure_ocr().warning
        if hinweis:
            log.warning(hinweis)
        server = ThreadingHTTPServer((args.host, args.port), _Handler)
        log.info("pdf-notes-Dienst auf %s:%s", args.host, args.port)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
