"""Export: Stimmen als PDF/PNG mit Dateinamen-Vorlage, PDF-Metadaten und optionaler Tablet-Aufbereitung."""

from __future__ import annotations

import io
import os
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional, Sequence, Tuple

from PIL import Image, ImageFilter, ImageMath, ImageOps

from .naming import Naming, instrument_name, instrument_text, part_filename, sanitize, voice_text
from .sources import open_document

if TYPE_CHECKING:  # pragma: no cover
    from .core import DocumentResult, PageScan, Part
    from .program import Musician

TABLET_DPI = 200  # für Schwarzweiß auf Tablets scharf genug, ein Drittel weniger Pixel als 300 dpi
EXPORT_WORKERS = max(1, min(8, (os.cpu_count() or 2) - 1))  # Threads für die Tablet-Aufbereitung


@dataclass
class ExportOptions:
    export_format: str = "pdf"  # pdf | png
    group_by_title: bool = False
    group_by_instrument: bool = False
    skip_copies: bool = False
    naming: Naming = field(default_factory=Naming)
    metadata: bool = True  # Titel, Komponist, Instrument in die PDF schreiben
    optimize: bool = False  # für Tablets: Schwarzweiß, Licht ausgleichen, Ränder zuschneiden
    # Was exportiert wird (für plan_export/execute_plan):
    parts: bool = True  # Einzelstimmen
    reports: bool = False  # Übersicht.csv (+ Vollständigkeit.csv, falls Besetzungslisten vorhanden)
    books: bool = False  # eine Mappe pro Stimme des Programms
    program_name: str = ""  # leer = "Programm"
    musicians: List["Musician"] = field(default_factory=list)  # Besetzung (für Musikerordner und "fehlt")
    musician_folders: bool = False  # Ordner pro Musiker (nur mit Besetzung)
    musician_books: bool = False  # persönliche Mappe im Musikerordner

    @property
    def program(self) -> str:
        return self.program_name.strip() or "Programm"


@dataclass
class ExportedPart:
    """Eine exportierte Stimme (für Übersicht und Berichte)."""

    title: str
    part: "Part"
    paths: List[Path]
    result: Optional["DocumentResult"] = None  # Stück der Stimme (Schlüssel für die Übersicht)


# --- Seiten rendern -----------------------------------------------------------


def render_unit(document, unit: "PageScan", dpi: int) -> Image.Image:
    """Einheit (ganze Seite oder Bereich) aufrecht als Graustufenbild."""
    import fitz  # type: ignore

    page = document[unit.page_index]
    if unit.rotation:
        pix = page.get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72).prerotate(unit.rotation),
                              colorspace=fitz.csGRAY, alpha=False)
    else:
        clip = fitz.Rect(unit.clip) if unit.clip else None
        pix = page.get_pixmap(dpi=dpi, clip=clip, colorspace=fitz.csGRAY, alpha=False)
    return Image.frombytes("L", (pix.width, pix.height), pix.samples)


def content_box(image: Image.Image) -> Optional[tuple]:
    """Bereich mit Noten/Text; einzelne Staubpunkte am Rand werden ignoriert."""
    dark = image.point(lambda v: 255 if v < 160 else 0)
    factor = 8
    small = dark.resize((max(1, image.width // factor), max(1, image.height // factor)), Image.BOX)
    box = small.point(lambda v: 255 if v > 12 else 0).getbbox()
    if box is None:
        return None
    return box[0] * factor, box[1] * factor, min(image.width, (box[2] + 1) * factor), \
        min(image.height, (box[3] + 1) * factor)


def even_out_lighting(image: Image.Image) -> Image.Image:
    """Jedes Pixel durch die lokale Papierhelligkeit teilen: Schatten und Vergilbung werden weiß.

    Die Papierhelligkeit stammt aus einer stark verkleinerten Fassung, in der ein Maximumfilter die
    dunklen Noten entfernt; das ist schnell und kommt ohne numpy aus.
    """
    small = image.resize((max(1, image.width // 16), max(1, image.height // 16)), Image.BOX)
    background = small.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(2))
    background = background.resize(image.size, Image.BILINEAR)
    ratio = ImageMath.lambda_eval(lambda a: a["page"] * 255.0 / (a["paper"] + 1.0), page=image, paper=background)
    return ratio.convert("L")  # Werte über 255 werden dabei abgeschnitten


def optimize_for_tablet(image: Image.Image) -> Image.Image:
    """Reines Schwarzweiß mit knappem Rand: gestochen scharf auf dem Tablet und 4- bis 25-mal kleiner
    als die Graustufen-Scans (Noten sind ohnehin schwarz auf weiß)."""
    image = ImageOps.autocontrast(even_out_lighting(image), cutoff=0.5)
    box = content_box(image)
    if box:
        pad = round(0.015 * max(image.size))
        image = image.crop((max(0, box[0] - pad), max(0, box[1] - pad),
                            min(image.width, box[2] + pad), min(image.height, box[3] + pad)))
    # Ohne Dithering: Das Bild ist nach der Schwelle schon rein schwarz/weiß, Dithering kostet nur Zeit.
    return image.point(lambda v: 255 if v > 160 else 0).convert("1", dither=Image.Dither.NONE)


def _tablet_png(image: Image.Image) -> Tuple[bytes, int, int]:
    image = optimize_for_tablet(image)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)  # 1 Bit: verlustfrei und winzig
    return buffer.getvalue(), image.width, image.height


class TabletPages:
    """Für Tablets aufbereitete Einheiten (PNG), parallel erzeugt und je Einheit nur einmal.

    Gerendert wird nacheinander im aufrufenden Thread (PyMuPDF ist nicht threadsicher), die
    Bildbearbeitung läuft in Threads – Pillow gibt dabei die GIL frei. Mappen und Musikerordner
    enthalten dieselbe Stimme oft mehrfach; sie wird so nur einmal aufbereitet.
    """

    def __init__(self) -> None:
        # id(Einheit) -> (Einheit, PNG, Breite, Höhe); die Einheit wird festgehalten, damit die id eindeutig bleibt
        self._done: Dict[int, Tuple["PageScan", Tuple[bytes, int, int]]] = {}

    def prepare(self, document, units: Sequence["PageScan"]) -> None:
        todo, seen = [], set()
        for unit in units:
            if id(unit) not in self._done and id(unit) not in seen:
                seen.add(id(unit))
                todo.append(unit)
        if not todo:
            return
        if len(todo) == 1:
            self._done[id(todo[0])] = (todo[0], _tablet_png(render_unit(document, todo[0], TABLET_DPI)))
            return
        in_flight: deque = deque()
        limit = EXPORT_WORKERS * 2  # begrenzt die Zahl gerenderter Graustufenbilder im Speicher
        with ThreadPoolExecutor(max_workers=EXPORT_WORKERS) as pool:
            for unit in todo:
                in_flight.append((unit, pool.submit(_tablet_png, render_unit(document, unit, TABLET_DPI))))
                if len(in_flight) >= limit:
                    done, future = in_flight.popleft()
                    self._done[id(done)] = (done, future.result())
            while in_flight:
                done, future = in_flight.popleft()
                self._done[id(done)] = (done, future.result())

    def get(self, document, unit: "PageScan") -> Tuple[bytes, int, int]:
        self.prepare(document, [unit])
        return self._done[id(unit)][1]


# --- Schreiben ----------------------------------------------------------------


def _unrotated_clip(page, clip):
    """``show_pdf_page`` erwartet den Ausschnitt im ungedrehten Seitenraum; ``clip`` ist im gedrehten."""
    return (clip * page.derotation_matrix).normalize() if page.rotation else clip


def append_units(new_document, document, units: Sequence["PageScan"], optimize: bool = False,
                 tablet: Optional[TabletPages] = None) -> None:
    """Hängt Einheiten an ``new_document`` an: ganze Seiten unverändert, Seitenbereiche zugeschnitten,
    mit ``optimize`` als aufbereitetes Schwarzweißbild (aus ``tablet``, falls schon vorbereitet)."""
    import fitz  # type: ignore

    if optimize:
        tablet = tablet or TabletPages()
        tablet.prepare(document, units)
    for unit in units:
        if optimize:
            png, width, height = tablet.get(document, unit)
            scale = 72 / TABLET_DPI
            page = new_document.new_page(width=width * scale, height=height * scale)
            page.insert_image(page.rect, stream=png)
        elif unit.clip is None:
            new_document.insert_pdf(document, from_page=unit.page_index, to_page=unit.page_index)
            if unit.rotation:
                new_page = new_document[-1]
                new_page.set_rotation((new_page.rotation + unit.rotation) % 360)
        else:
            # Seite unverändert übernehmen und nur den sichtbaren Bereich (CropBox) setzen, im ungedrehten
            # Seitenraum; die Drehung der Vorlage bleibt an der Seite. (show_pdf_page mit Ausschnitt lieferte
            # bei gedrehten Vorlagen – /Rotate 90/270, z. B. A3-Scans – den falschen Bereich.)
            source = document[unit.page_index]
            new_document.insert_pdf(document, from_page=unit.page_index, to_page=unit.page_index)
            new_document[-1].set_cropbox(_unrotated_clip(source, fitz.Rect(unit.clip)))


def export_units_as_pdf(document, units: Sequence["PageScan"], output_path: str | Path,
                        metadata: Optional[dict] = None, optimize: bool = False,
                        tablet: Optional[TabletPages] = None) -> None:
    import fitz  # type: ignore

    new_document = fitz.open()
    append_units(new_document, document, units, optimize, tablet)
    if metadata:
        new_document.set_metadata({**new_document.metadata, **metadata})
    new_document.save(output_path, garbage=3, deflate=True)
    new_document.close()


def export_unit_as_png(document, unit: "PageScan", output_path: str | Path, optimize: bool = False,
                       tablet: Optional[TabletPages] = None) -> None:
    if optimize:
        Path(output_path).write_bytes((tablet or TabletPages()).get(document, unit)[0])
    else:
        render_unit(document, unit, 144).save(output_path)


def export_root(export_dir: str | Path, title: str, group_by_title: bool) -> Path:
    """Zielordner eines Stücks: direkt im Export-Ordner oder in einem Unterordner mit dem Stücktitel."""
    root = Path(export_dir)
    return root / (sanitize(title) or "Unbekanntes Werk") if group_by_title else root


def unique_path(path: Path, used: set) -> Path:
    """Innerhalb eines Exportlaufs nichts überschreiben: zwei Stücke mit gleichem Titel (z. B. zwei
    Ausgaben) erzeugen sonst gleichnamige Dateien. Ein Doppel bekommt " (2)", " (3)" … angehängt."""
    candidate, number = path, 2
    while str(candidate).lower() in used:
        candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
        number += 1
    used.add(str(candidate).lower())
    return candidate


def part_subject(part: "Part", naming: Naming) -> str:
    """Anzeigetext einer Stimme, z. B. "Flöte in C – 1. Stimme" (auch Betreff der PDF)."""
    if part.label is not None:
        instrument = instrument_text(part.label, naming)
        voice = voice_text(part.label.voice, naming)
        return f"{instrument} – {voice}" if voice else instrument
    return "Besetzungsliste" if part.kind == "roster" else "Unbekannte Stimme"


def part_metadata(title: str, composer: str, part: "Part", naming: Naming) -> dict:
    """Felder, die Notenapps (forScore, MobileSheets) und Dateimanager anzeigen."""
    if part.label is not None:
        voice = voice_text(part.label.voice, naming)
        keywords = [instrument_name(part.label.instrument, naming), part.label.tuning, voice]
    else:
        keywords = []
    return {
        "title": title,
        "author": composer,
        "subject": part_subject(part, naming),
        "keywords": ", ".join(k for k in keywords if k),
        "creator": "PDF-Notes",
    }


def selected_parts(parts: Sequence["Part"], skip_copies: bool) -> List["Part"]:
    """Die zu exportierenden Stimmen eines Stücks (mit ``skip_copies`` ohne Kopien)."""
    return [p for p in parts if p.copy_number == 1] if skip_copies else list(parts)


@dataclass
class PartTarget:
    """Zieldateien einer Stimme: eine PDF, bei PNG je Seite eine Datei."""

    part: "Part"
    paths: List[Path]
    result: Optional["DocumentResult"] = None  # Stück der Stimme (Schlüssel für die Übersicht)


def part_targets(result: "DocumentResult", parts: Sequence["Part"], root: Path, naming: Naming,
                 export_format: str, group_by_instrument: bool, used: set) -> List[PartTarget]:
    """Dateipfade der Stimmen eines Stücks unterhalb von ``root``. Planer und Schreiber nutzen genau diese
    Funktion, damit geplante und geschriebene Dateien nie auseinanderlaufen."""
    png = str(export_format).lower() == "png"
    targets: List[PartTarget] = []
    for part in parts:
        folder = root
        if group_by_instrument and part.folder:
            folder = root / (sanitize(instrument_name(part.folder, naming)) or part.folder)
        name = part_filename(result.title, part, naming, result.composer)
        if png:
            count = len(part.pages)
            paths = [unique_path(folder / f"{name}{f' - Seite {k}' if count > 1 else ''}.png", used)
                     for k in range(1, count + 1)]
        else:
            paths = [unique_path(folder / f"{name}.pdf", used)]
        targets.append(PartTarget(part, paths))
    return targets


def export_document(
    result: "DocumentResult",
    export_dir: str | Path,
    export_format: str = "pdf",
    group_by_title: bool = False,
    group_by_instrument: bool = False,
    skip_copies: bool = False,
    used: Optional[set] = None,
    naming: Optional[Naming] = None,
    metadata: bool = True,
    optimize: bool = False,
) -> List[ExportedPart]:
    """Exportiert alle Stimmen eines Stücks.

    ``used`` sammelt die Dateinamen eines Exportlaufs über mehrere Stücke hinweg.
    """
    naming = naming or Naming()
    used = used if used is not None else set()
    _, parts = result.assemble()
    parts = selected_parts(parts, skip_copies)
    root = export_root(export_dir, result.title, group_by_title)
    root.mkdir(parents=True, exist_ok=True)
    png = str(export_format).lower() == "png"
    exported: List[ExportedPart] = []
    document = open_document(result.source)
    tablet = TabletPages() if optimize else None
    try:
        if tablet:  # alle Seiten des Stücks auf einmal: verteilt sich besser auf die Kerne als je Stimme
            tablet.prepare(document, [result.scans[i] for part in parts for i in part.pages])
        for target in part_targets(result, parts, root, naming, export_format, group_by_instrument, used):
            part = target.part
            target.paths[0].parent.mkdir(parents=True, exist_ok=True)
            units = [result.scans[i] for i in part.pages]
            if png:
                for unit, path in zip(units, target.paths):
                    export_unit_as_png(document, unit, path, optimize, tablet)
            else:
                meta = part_metadata(result.title, result.composer, part, naming) if metadata else None
                export_units_as_pdf(document, units, target.paths[0], meta, optimize, tablet)
            exported.append(ExportedPart(result.title, part, target.paths, result))
    finally:
        document.close()
    return exported
