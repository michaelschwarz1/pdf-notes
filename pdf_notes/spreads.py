"""Doppelseiten erkennen: zwei Hochformat-Seiten nebeneinander auf einem Querformat-Blatt (z. B. A3-Scans).

Erkannt wird am Bild, nicht an der OCR: Zwischen den beiden Seiten liegt ein senkrechter Streifen ohne
Druck. Bei einem einzelnen Querformat-Blatt laufen die Notenlinien über die Mitte hinweg.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional

from PIL import Image, ImageOps

from .fitzlock import FITZ_LOCK

SPREAD_DPI = 40
MIN_ASPECT = 1.35  # Breite/Höhe: A4/A3 quer (1,41); Marschbuch-Karten (ca. 1,28) bleiben ganz
BLANK_COLUMN = 0.012  # so viel dunkler als das hellste Papier darf eine leere Spalte sein (Staub, Rauschen)
MAX_STREAK = 0.012  # schmale dunkle Streifen im Bund (Falz, Heftung) überbrücken, Anteil der Breite
MIN_GUTTER = 0.015  # Mindestbreite des leeren Streifens, Anteil der Breite
CENTER = (0.4, 0.6)  # der Streifen muss diesen mittleren Bereich berühren
BLANK_HALF = 0.006  # mittlere Dunkelheit über Papier, unter der eine Hälfte als leer gilt


@dataclass(frozen=True)
class Spread:
    split: float  # Anteil der Breite, an dem geteilt wird
    left_blank: bool = False
    right_blank: bool = False

    def to_json(self) -> list:
        return [self.split, self.left_blank, self.right_blank]

    @classmethod
    def from_json(cls, data) -> Optional["Spread"]:
        return cls(float(data[0]), bool(data[1]), bool(data[2])) if data else None


def _ink_profile(image: Image.Image) -> List[float]:
    """Mittlere Dunkelheit je Spalte über dem Papierton (0..1).

    Mittelwert statt Schwellwert: Dünne Notenlinien werden in kleiner Auflösung grau und fielen sonst weg.
    Der Papierton ist die hellste Spalte (5 %-Quantil), damit auch graue oder vergilbte Scans gehen.
    """
    dark = ImageOps.invert(image.convert("L"))
    profile = [v / 255 for v in dark.resize((dark.width, 1), Image.BOX).tobytes()]
    paper = sorted(profile)[len(profile) // 20]
    return [max(0.0, v - paper) for v in profile]


def find_spread_in_image(image: Image.Image) -> Optional[Spread]:
    """Teilung einer Doppelseite im Bild, sonst ``None``."""
    width, height = image.size
    if width < MIN_ASPECT * height:
        return None
    profile = _ink_profile(image)
    blank = [v <= BLANK_COLUMN for v in profile]
    # Schmale dunkle Streifen zwischen leeren Spalten (Falz) zählen als leer.
    streak = max(1, round(width * MAX_STREAK))
    k = 0
    while k < width:
        if blank[k]:
            k += 1
            continue
        end = k
        while end < width and not blank[end]:
            end += 1
        if 0 < k and end < width and end - k <= streak:
            for j in range(k, end):
                blank[j] = True
        k = end

    lo, hi = round(width * CENTER[0]), round(width * CENTER[1])
    best: Optional[tuple] = None
    k = 0
    while k < width:
        if not blank[k]:
            k += 1
            continue
        end = k
        while end < width and blank[end]:
            end += 1
        if k < hi and end > lo and (best is None or end - k > best[1] - best[0]):
            best = (k, end)
        k = end
    if best is None or best[1] - best[0] < width * MIN_GUTTER:
        return None

    start, end = best
    middle = width / 2
    split = middle if start <= middle <= end else (start + end) / 2
    left = profile[: round(split)]
    right = profile[round(split):]
    left_blank = sum(left) / max(1, len(left)) < BLANK_HALF
    right_blank = sum(right) / max(1, len(right)) < BLANK_HALF
    if left_blank and right_blank:
        return None  # leeres Blatt
    if not (left_blank or right_blank) and (start == 0 or end == width):
        return None  # Streifen am Rand, keiner in der Mitte
    return Spread(round(split / width, 4), left_blank, right_blank)


def find_spread(page) -> Optional[Spread]:
    """Doppelseite auf einer PDF-Seite (PyMuPDF) erkennen; Koordinaten wie ``page.rect``."""
    import fitz  # type: ignore

    with FITZ_LOCK:
        rect = page.rect
        if rect.width < MIN_ASPECT * rect.height:
            return None
        pix = page.get_pixmap(dpi=SPREAD_DPI, colorspace=fitz.csGRAY, alpha=False)
        image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    return find_spread_in_image(image)
