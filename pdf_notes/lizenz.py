"""Lizenzangaben für App und Dienst: Lizenz, Copyright, Adresse des Quellcodes, Fremdkomponenten.

pdf-notes steht unter der AGPL-3.0-or-later (wegen PyMuPDF). Wer die App oder die ``.exe`` weitergibt,
gibt den Quellcode mit; die App nennt deshalb im Dialog „Über“ Lizenz und Quellcode-Adresse und zeigt
den Lizenztext an.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List, Optional, Tuple

LIZENZ = "AGPL-3.0-or-later"
LIZENZ_NAME = "GNU Affero General Public License, Version 3 oder später"
COPYRIGHT = "Copyright (C) 2026 Michael Schwarz"
QUELLTEXT_STANDARD = "https://github.com/michaelschwarz1/pdf-notes"

# (Komponente, Lizenz) – was in der .exe steckt und nicht von pdf-notes selbst stammt
FREMDKOMPONENTEN: List[Tuple[str, str]] = [
    ("PyMuPDF / MuPDF", "AGPL-3.0"),
    ("Tesseract OCR", "Apache-2.0"),
    ("Pillow", "MIT-CMU (HPND)"),
    ("pillow-heif / libheif", "BSD-3-Clause / LGPL-3.0"),
    ("x265 (in pillow-heif)", "GPL-2.0"),
    ("pytesseract", "Apache-2.0"),
    ("tkinterdnd2 / tkdnd", "MIT / BSD"),
    ("Python", "PSF-2.0"),
    ("Schriften Inter, DM Serif Display", "SIL Open Font License 1.1"),
]


def quelltext() -> str:
    """Adresse des Quellcodes; wer eine geänderte Fassung weitergibt, setzt ``PDF_NOTES_QUELLTEXT``."""
    return os.environ.get("PDF_NOTES_QUELLTEXT") or QUELLTEXT_STANDARD


def lizenzdatei() -> Optional[Path]:
    """Pfad zur Datei LICENSE: in der .exe im Bundle-Ordner, sonst im Projektordner."""
    kandidaten = []
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        kandidaten.append(Path(bundle) / "LICENSE")
    kandidaten.append(Path(__file__).resolve().parent.parent / "LICENSE")
    return next((p for p in kandidaten if p.is_file()), None)


def _gebuendelt(name: str) -> Optional[Path]:
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle and (Path(bundle) / name).is_file():
        return Path(bundle) / name
    return None


def fremdlizenzen() -> Optional[str]:
    """Volltexte der Fremdlizenzen, die der Build in die .exe legt (``THIRD-PARTY-LICENSES.txt``); sonst ``None``."""
    datei = _gebuendelt("THIRD-PARTY-LICENSES.txt")
    if datei is None:
        return None
    try:
        return datei.read_text(encoding="utf-8")
    except OSError:  # pragma: no cover
        return None


def lizenztext() -> str:
    """Volltext der Lizenz; fehlt die Datei, ein Verweis auf die Adresse des Quellcodes."""
    datei = lizenzdatei()
    if datei is not None:
        try:
            return datei.read_text(encoding="utf-8")
        except OSError:  # pragma: no cover
            pass
    return (f"{LIZENZ_NAME} ({LIZENZ}).\n\nDer Lizenztext liegt dem Quellcode bei: {quelltext()}\n"
            "sowie unter https://www.gnu.org/licenses/agpl-3.0.html")


def hinweistext() -> str:
    """Kurzer Hinweis für den Dialog „Über“."""
    return (f"{COPYRIGHT}\n"
            f"Freie Software unter der {LIZENZ_NAME}.\n"
            "Sie dürfen sie weitergeben und verändern, aber nur mit Quellcode und unter derselben Lizenz.\n"
            "Ohne jede Gewährleistung.")


def fremdkomponenten_text() -> str:
    breite = max(len(name) for name, _ in FREMDKOMPONENTEN)
    zeilen = [f"  {name.ljust(breite)}  {lizenz}" for name, lizenz in FREMDKOMPONENTEN]
    return "Enthaltene Fremdkomponenten:\n" + "\n".join(zeilen)
