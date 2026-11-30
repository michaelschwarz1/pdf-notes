"""OCR-Anbindung: liefert erkannte Wörter mit Position statt nur Fließtext."""

from __future__ import annotations

import logging
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import fitz
from PIL import Image

from .fitzlock import FITZ_LOCK

try:
    import pytesseract
except ImportError:  # pragma: no cover
    pytesseract = None

log = logging.getLogger(__name__)

PROJECT_TESSDATA = Path(__file__).resolve().parent.parent / "tessdata"
WANTED_LANGUAGES = ("deu", "eng")

# In der gepackten .exe (PyInstaller) liegen Tesseract und die Sprachmodelle im Entpackordner.
BUNDLE_DIR: Optional[Path] = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else None  # type: ignore[attr-defined]


@dataclass(frozen=True)
class OcrWord:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    conf: float

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class OcrConfig:
    binary: Optional[str]
    tessdata: Optional[str]
    languages: str
    warning: Optional[str] = None


_CONFIG: Optional[OcrConfig] = None


def _find_tesseract_binary() -> Optional[str]:
    if pytesseract is None:
        return None
    if BUNDLE_DIR and (BUNDLE_DIR / "tesseract" / "tesseract.exe").exists():
        return str(BUNDLE_DIR / "tesseract" / "tesseract.exe")
    candidate = pytesseract.pytesseract.tesseract_cmd
    if candidate and os.path.exists(candidate):
        return candidate
    if shutil.which("tesseract"):
        return shutil.which("tesseract")
    for path in (
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ):
        if os.path.exists(path):
            return path
    return None


def _find_tessdata() -> Optional[str]:
    """Bevorzugt einen projektlokalen tessdata-Ordner (enthält das deutsche Modell)."""
    explicit = os.environ.get("PDF_NOTES_TESSDATA")
    if explicit:
        return explicit
    if BUNDLE_DIR and (BUNDLE_DIR / "tessdata" / "deu.traineddata").exists():
        return str(BUNDLE_DIR / "tessdata")
    if (PROJECT_TESSDATA / "deu.traineddata").exists():
        return str(PROJECT_TESSDATA)
    return os.environ.get("TESSDATA_PREFIX")


def configure_ocr() -> OcrConfig:
    """Findet Tesseract und die Sprachmodelle. Das Ergebnis wird zwischengespeichert."""
    global _CONFIG
    if _CONFIG is not None:
        return _CONFIG

    binary = _find_tesseract_binary()
    if binary is None:
        _CONFIG = OcrConfig(None, None, "", "Tesseract wurde nicht gefunden. Bitte installieren (siehe README).")
        return _CONFIG

    pytesseract.pytesseract.tesseract_cmd = binary
    tessdata = _find_tessdata()
    if tessdata:
        # Über die Umgebung statt --tessdata-dir: pytesseract zerlegt Pfade mit Leerzeichen sonst falsch.
        os.environ["TESSDATA_PREFIX"] = tessdata

    try:
        available = set(pytesseract.get_languages(config=""))
    except Exception as exc:  # pragma: no cover - abhängig von der Installation
        _CONFIG = OcrConfig(binary, tessdata, "", f"Tesseract konnte nicht gestartet werden: {exc}")
        return _CONFIG

    languages = [lang for lang in WANTED_LANGUAGES if lang in available]
    warning = None
    if "deu" not in available:
        warning = (
            "Deutsches OCR-Modell fehlt, Umlaute und Instrumentnamen werden schlechter erkannt. "
            "Abhilfe: python -m pdf_notes.setup_ocr"
        )
        log.warning(warning)
    if not languages:
        languages = sorted(available - {"osd"})[:1]
    _CONFIG = OcrConfig(binary, tessdata, "+".join(languages), warning)
    return _CONFIG


def render_region(page: fitz.Page, top: float = 0.0, bottom: float = 1.0, dpi: int = 300,
                  rotate: int = 0) -> Image.Image:
    """Rendert einen horizontalen Streifen der Seite (Anteile 0..1 der Seitenhöhe) in Graustufen.

    ``rotate`` dreht die Seite vor dem Zuschneiden (PyMuPDF-Konvention: Grad, im Bild im Uhrzeigersinn);
    der Streifen bezieht sich dann auf die gedrehte Ansicht.
    """
    with FITZ_LOCK:  # PyMuPDF ist nicht threadsicher (Vorschau in „Prüfen“ läuft parallel)
        if rotate:
            pix = page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72).prerotate(rotate), colorspace=fitz.csGRAY,
                                  alpha=False)
            image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
            return image.crop((0, round(image.height * top), image.width, round(image.height * bottom)))
        rect = page.rect
        clip = fitz.Rect(rect.x0, rect.y0 + rect.height * top, rect.x1, rect.y0 + rect.height * bottom)
        pix = page.get_pixmap(dpi=dpi, clip=clip, colorspace=fitz.csGRAY, alpha=False)
        return Image.frombytes("L", (pix.width, pix.height), pix.samples)


def staff_lines_horizontal(page: fitz.Page) -> bool:
    """Liegen die Notenlinien waagerecht? Bei Noten schwankt die Helligkeit über die Zeilen dann viel
    stärker als über die Spalten; bei einer um 90° gedrehten Seite ist es umgekehrt."""
    import statistics

    with FITZ_LOCK:
        pix = page.get_pixmap(dpi=40, colorspace=fitz.csGRAY, alpha=False)
        image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    rows = image.resize((1, image.height), Image.BOX).tobytes()
    columns = image.resize((image.width, 1), Image.BOX).tobytes()
    return statistics.pstdev(rows) >= statistics.pstdev(columns)


def ocr_words(image: Image.Image) -> List[OcrWord]:
    """Erkennt Wörter samt Bounding-Box. psm 11 (sparse text) passt zu verstreuten Kopfzeilen."""
    config = configure_ocr()
    if not config.languages:
        raise RuntimeError(config.warning or "Keine OCR-Engine verfügbar.")
    data = pytesseract.image_to_data(
        image, lang=config.languages, config="--psm 11", output_type=pytesseract.Output.DICT
    )
    words: List[OcrWord] = []
    for i, text in enumerate(data["text"]):
        text = (text or "").strip()
        if not text:
            continue
        left, top = data["left"][i], data["top"][i]
        words.append(
            OcrWord(text, left, top, left + data["width"][i], top + data["height"][i], float(data["conf"][i]))
        )
    return words


def ocr_page(page: fitz.Page, dpi: int = 300) -> str:
    """Fließtext der ganzen Seite (für Diagnosezwecke)."""
    return " ".join(word.text for word in ocr_words(render_region(page, dpi=dpi)))
