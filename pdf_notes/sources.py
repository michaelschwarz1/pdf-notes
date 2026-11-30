"""Eingabequellen: PDFs und Bilder (Scans, Handyfotos), die zu einem PDF-Dokument werden.

Bilder im selben Ordner bilden ein Stück. Fotos werden nach EXIF aufgerichtet, auf Druckauflösung
verkleinert und auf Wunsch entzerrt (Blatt im Foto finden, Perspektive und Schräglage korrigieren).
"""

from __future__ import annotations

import io
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from PIL import Image, ImageOps, ImageSequence

from .fitzlock import FITZ_LOCK

try:  # HEIC/HEIF (iPhone) – optional
    from pillow_heif import register_heif_opener

    register_heif_opener()
    HEIC_SUPPORTED = True
except ImportError:  # pragma: no cover
    HEIC_SUPPORTED = False

PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".heic", ".heif"}
MAX_IMAGE_SIDE = 3500  # ~ A4 bei 300 dpi; größere Fotos blähen nur die Export-PDFs auf
PAGE_WIDTH_PT = 595.0  # A4-Breite; Höhe ergibt sich aus dem Seitenverhältnis des Bildes


@dataclass
class Source:
    """Ein Stück: eine PDF-Datei oder eine Gruppe von Bildern."""

    paths: List[Path]
    name: str  # Anzeige und Titel-Vorschlag
    is_images: bool = False
    correct_photos: bool = True

    @property
    def key(self) -> str:
        return str(self.paths[0].resolve()) if not self.is_images else "images:" + str(self.paths[0].parent.resolve())

    @property
    def display(self) -> str:
        if self.is_images:
            return f"{self.paths[0].parent}  ({len(self.paths)} Bilder)"
        return str(self.paths[0])

    @classmethod
    def from_path(cls, path: str | Path) -> "Source":
        path = Path(path)
        return cls([path], path.stem, path.suffix.lower() in IMAGE_EXTENSIONS)


def _natural_key(path: Path) -> list:
    """"Foto 2" vor "Foto 10"."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", path.name)]


def is_supported(path: Path) -> bool:
    suffix = path.suffix.lower()
    return suffix in PDF_EXTENSIONS or (suffix in IMAGE_EXTENSIONS and (HEIC_SUPPORTED or suffix not in {".heic", ".heif"}))


def group_sources(paths: Iterable[Path]) -> List[Source]:
    """PDFs einzeln, Bilder nach Ordner gruppiert (ein Ordner = ein Stück)."""
    sources: List[Source] = []
    image_groups: Dict[Path, List[Path]] = {}
    for path in paths:
        if not is_supported(path):
            continue
        if path.suffix.lower() in PDF_EXTENSIONS:
            sources.append(Source.from_path(path))
        else:
            image_groups.setdefault(path.parent, []).append(path)
    for folder, images in image_groups.items():
        images = sorted(set(images), key=_natural_key)
        name = folder.name if len(images) > 1 else images[0].stem
        sources.append(Source(images, name, is_images=True))
    return sorted(sources, key=lambda s: s.display.lower())


def find_inputs(folder: Path, recursive: bool) -> List[Source]:
    pattern = "**/*" if recursive else "*"
    return group_sources(p for p in folder.glob(pattern) if p.is_file())


# --- Bilder zu PDF ------------------------------------------------------------


def load_images(path: Path) -> List[Image.Image]:
    """Alle Seiten einer Bilddatei (mehrseitiges TIFF), aufgerichtet nach EXIF."""
    with Image.open(path) as image:
        frames = [ImageOps.exif_transpose(frame.copy()) for frame in ImageSequence.Iterator(image)]
    return [frame.convert("RGB") if frame.mode not in ("L", "RGB") else frame for frame in frames]


def prepare_image(image: Image.Image, correct: bool) -> Image.Image:
    if correct:
        image = straighten_photo(image)
    longest = max(image.size)
    if longest > MAX_IMAGE_SIDE:
        factor = MAX_IMAGE_SIDE / longest
        image = image.resize((round(image.width * factor), round(image.height * factor)), Image.LANCZOS)
    return image


def images_to_pdf(paths: Sequence[Path], correct_photos: bool = True):
    """Erzeugt ein PDF-Dokument (im Speicher) mit einer Seite je Bild."""
    import fitz  # type: ignore

    with FITZ_LOCK:
        document = fitz.open()
    for path in paths:
        for image in load_images(path):
            image = prepare_image(image, correct_photos)  # rechenintensiv, ohne Sperre
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=88, optimize=True)
            with FITZ_LOCK:
                page = document.new_page(width=PAGE_WIDTH_PT, height=PAGE_WIDTH_PT * image.height / image.width)
                page.insert_image(page.rect, stream=buffer.getvalue())
    return document


def open_document(source: Source):
    import fitz  # type: ignore

    if source.is_images:
        return images_to_pdf(source.paths, source.correct_photos)
    with FITZ_LOCK:
        return fitz.open(source.paths[0])


# --- Fotos entzerren ----------------------------------------------------------

Point = Tuple[float, float]


def straighten_photo(image: Image.Image) -> Image.Image:
    """Perspektive (Blatt im Foto) und leichte Schräglage korrigieren; unklare Fälle bleiben unverändert."""
    corners = find_paper_corners(image)
    if corners is not None:
        image = warp_to_rectangle(image, corners)
    angle = estimate_skew(image)
    if abs(angle) >= 0.3:
        image = image.rotate(angle, resample=Image.BICUBIC, expand=False, fillcolor="white")
    return image


def _otsu_threshold(gray: Image.Image) -> int:
    histogram = gray.histogram()[:256]
    total = sum(histogram)
    sum_all = sum(i * h for i, h in enumerate(histogram))
    best, threshold, weight_bg, sum_bg = 0.0, 128, 0, 0
    for level, count in enumerate(histogram):
        weight_bg += count
        if not weight_bg or weight_bg == total:
            continue
        sum_bg += level * count
        mean_bg = sum_bg / weight_bg
        mean_fg = (sum_all - sum_bg) / (total - weight_bg)
        between = weight_bg * (total - weight_bg) * (mean_bg - mean_fg) ** 2
        if between > best:
            best, threshold = between, level
    return threshold


def find_paper_corners(image: Image.Image, work_size: int = 500) -> Optional[List[Point]]:
    """Ecken des hellen Blattes vor dunklerem Hintergrund (oben links, oben rechts, unten rechts, unten links).

    Liefert None, wenn das Blatt das Bild ohnehin ausfüllt (Scan) oder keine plausible Fläche gefunden wird.
    """
    gray = ImageOps.grayscale(image)
    scale = work_size / max(gray.size)
    small = gray.resize((max(1, round(gray.width * scale)), max(1, round(gray.height * scale))), Image.BOX)
    threshold = _otsu_threshold(small)
    width, height = small.size
    pixels = small.tobytes()
    # Gesucht sind die äußersten hellen Punkte in den vier Diagonalrichtungen. Dunkle Noten auf dem
    # Blatt stören dabei nicht, nur helle Flecken im Hintergrund (dann greift die Plausibilitätsprüfung).
    bright = [[pixels[y * width + x] > threshold for x in range(width)] for y in range(height)]
    tl = tr = br = bl = None
    for y in range(height):
        row = bright[y]
        for x in range(width):
            if not row[x]:
                continue
            s, d = x + y, x - y
            if tl is None or s < tl[0]:
                tl = (s, x, y)
            if br is None or s > br[0]:
                br = (s, x, y)
            if tr is None or d > tr[0]:
                tr = (d, x, y)
            if bl is None or d < bl[0]:
                bl = (d, x, y)
    if tl is None:
        return None
    quad = [(tl[1], tl[2]), (tr[1], tr[2]), (br[1], br[2]), (bl[1], bl[2])]
    area = _polygon_area(quad)
    if not 0.25 * width * height <= area <= 0.92 * width * height:
        return None  # füllt das Bild (Scan) oder zu klein/unklar
    if not _is_convex(quad):
        return None
    return [(x / scale, y / scale) for x, y in quad]


def _polygon_area(points: Sequence[Point]) -> float:
    return abs(sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(points, points[1:] + points[:1]))) / 2


def _is_convex(points: Sequence[Point]) -> bool:
    signs = set()
    for i in range(4):
        (x0, y0), (x1, y1), (x2, y2) = points[i], points[(i + 1) % 4], points[(i + 2) % 4]
        cross = (x1 - x0) * (y2 - y1) - (y1 - y0) * (x2 - x1)
        if cross:
            signs.add(cross > 0)
    return len(signs) == 1


def _solve(matrix: List[List[float]], vector: List[float]) -> List[float]:
    """Lineares Gleichungssystem (Gauß mit Pivotsuche); 8x8 für die Perspektive."""
    n = len(vector)
    a = [row[:] + [value] for row, value in zip(matrix, vector)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(a[r][col]))
        a[col], a[pivot] = a[pivot], a[col]
        for row in range(n):
            if row != col and a[col][col]:
                factor = a[row][col] / a[col][col]
                a[row] = [x - factor * y for x, y in zip(a[row], a[col])]
    return [a[i][n] / a[i][i] for i in range(n)]


def perspective_coefficients(target: Sequence[Point], source: Sequence[Point]) -> List[float]:
    """Koeffizienten für ``Image.transform(..., PERSPECTIVE)``: bildet Ziel- auf Quellpunkte ab."""
    matrix, vector = [], []
    for (x, y), (u, v) in zip(target, source):
        matrix.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        vector.append(u)
        matrix.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        vector.append(v)
    return _solve(matrix, vector)


def warp_to_rectangle(image: Image.Image, corners: Sequence[Point]) -> Image.Image:
    (tlx, tly), (trx, try_), (brx, bry), (blx, bly) = corners

    def dist(ax, ay, bx, by):
        return ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5

    width = round(max(dist(tlx, tly, trx, try_), dist(blx, bly, brx, bry)))
    height = round(max(dist(tlx, tly, blx, bly), dist(trx, try_, brx, bry)))
    target = [(0, 0), (width, 0), (width, height), (0, height)]
    coefficients = perspective_coefficients(target, corners)
    return image.transform((width, height), Image.PERSPECTIVE, coefficients, Image.BICUBIC)


def estimate_skew(image: Image.Image, max_angle: float = 4.0, step: float = 0.25) -> float:
    """Korrekturwinkel in Grad für ``Image.rotate``, mit dem die Notenlinien am waagerechtesten liegen."""
    gray = ImageOps.grayscale(image)
    scale = 800 / max(gray.size)
    small = gray.resize((max(1, round(gray.width * scale)), max(1, round(gray.height * scale))), Image.BOX)
    small = ImageOps.invert(small)  # Linien hell auf dunkel: Drehen füllt mit 0, ohne Rand-Artefakte

    def sharpness(angle: float) -> float:
        rotated = small.rotate(angle, resample=Image.BILINEAR)
        return statistics.pstdev(rotated.resize((1, rotated.height), Image.BOX).tobytes())

    steps = round(max_angle / step)
    scores = {k * step: sharpness(k * step) for k in range(-steps, steps + 1)}
    best = max(scores, key=scores.get)
    return best if scores[best] > scores[0.0] * 1.02 else 0.0
