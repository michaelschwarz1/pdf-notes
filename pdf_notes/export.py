"""Export: Stimmen als PDF/PNG mit Dateinamen-Vorlage, PDF-Metadaten und optionaler Tablet-Aufbereitung."""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, List, Optional, Sequence

from PIL import Image, ImageFilter, ImageMath, ImageOps

from .naming import Naming, instrument_name, instrument_text, part_filename, sanitize, voice_text
from .sources import open_document

if TYPE_CHECKING:  # pragma: no cover
    from .core import DocumentResult, PageScan, Part

TABLET_DPI = 200  # für Schwarzweiß auf Tablets scharf genug, ein Drittel weniger Pixel als 300 dpi


@dataclass
class ExportOptions:
    export_format: str = "pdf"  # pdf | png
    group_by_title: bool = False
    group_by_instrument: bool = False
    skip_copies: bool = False
    naming: Naming = field(default_factory=Naming)
    metadata: bool = True  # Titel, Komponist, Instrument in die PDF schreiben
    optimize: bool = False  # für Tablets: Schwarzweiß, Licht ausgleichen, Ränder zuschneiden


@dataclass
class ExportedPart:
    """Eine exportierte Stimme (für Übersicht und Berichte)."""

    title: str
    part: "Part"
    paths: List[Path]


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
    return image.point(lambda v: 255 if v > 160 else 0).convert("1")


# --- Schreiben ----------------------------------------------------------------


def _unrotated_clip(page, clip):
    """``show_pdf_page`` erwartet den Ausschnitt im ungedrehten Seitenraum; ``clip`` ist im gedrehten."""
    return (clip * page.derotation_matrix).normalize() if page.rotation else clip


def append_units(new_document, document, units: Sequence["PageScan"], optimize: bool = False) -> None:
    """Hängt Einheiten an ``new_document`` an: ganze Seiten unverändert, Seitenbereiche zugeschnitten,
    mit ``optimize`` als aufbereitetes Schwarzweißbild."""
    import fitz  # type: ignore

    for unit in units:
        if optimize:
            image = optimize_for_tablet(render_unit(document, unit, TABLET_DPI))
            buffer = io.BytesIO()
            image.save(buffer, format="PNG", optimize=True)  # 1 Bit: verlustfrei und winzig
            scale = 72 / TABLET_DPI
            page = new_document.new_page(width=image.width * scale, height=image.height * scale)
            page.insert_image(page.rect, stream=buffer.getvalue())
        elif unit.clip is None:
            new_document.insert_pdf(document, from_page=unit.page_index, to_page=unit.page_index)
            if unit.rotation:
                new_page = new_document[-1]
                new_page.set_rotation((new_page.rotation + unit.rotation) % 360)
        else:
            source = document[unit.page_index]
            clip = _unrotated_clip(source, fitz.Rect(unit.clip))
            # Im ungedrehten Raum zuschneiden und die Drehung der Vorlage übernehmen: so sieht der
            # Ausschnitt genauso aus wie auf der Originalseite.
            page = new_document.new_page(width=clip.width, height=clip.height)
            page.show_pdf_page(page.rect, document, unit.page_index, clip=clip)
            page.set_rotation(source.rotation)


def export_units_as_pdf(document, units: Sequence["PageScan"], output_path: str | Path,
                        metadata: Optional[dict] = None, optimize: bool = False) -> None:
    import fitz  # type: ignore

    new_document = fitz.open()
    append_units(new_document, document, units, optimize)
    if metadata:
        new_document.set_metadata({**new_document.metadata, **metadata})
    new_document.save(output_path, garbage=3, deflate=True)
    new_document.close()


def export_unit_as_png(document, unit: "PageScan", output_path: str | Path, optimize: bool = False) -> None:
    image = render_unit(document, unit, TABLET_DPI if optimize else 144)
    (optimize_for_tablet(image) if optimize else image).save(output_path)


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


def part_metadata(title: str, composer: str, part: "Part", naming: Naming) -> dict:
    """Felder, die Notenapps (forScore, MobileSheets) und Dateimanager anzeigen."""
    if part.label is not None:
        instrument = instrument_text(part.label, naming)
        voice = voice_text(part.label.voice, naming)
        subject = f"{instrument} – {voice}" if voice else instrument
        keywords = [instrument_name(part.label.instrument, naming), part.label.tuning, voice]
    else:
        subject = "Besetzungsliste" if part.kind == "roster" else "Unbekannte Stimme"
        keywords = []
    return {
        "title": title,
        "author": composer,
        "subject": subject,
        "keywords": ", ".join(k for k in keywords if k),
        "creator": "PDF-Notes",
    }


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
    if skip_copies:
        parts = [p for p in parts if p.copy_number == 1]
    root = export_root(export_dir, result.title, group_by_title)
    root.mkdir(parents=True, exist_ok=True)
    png = str(export_format).lower() == "png"
    exported: List[ExportedPart] = []
    document = open_document(result.source)
    try:
        for part in parts:
            folder = root
            if group_by_instrument and part.folder:
                folder = root / (sanitize(instrument_name(part.folder, naming)) or part.folder)
            folder.mkdir(parents=True, exist_ok=True)
            name = part_filename(result.title, part, naming, result.composer)
            units = [result.scans[i] for i in part.pages]
            paths: List[Path] = []
            if png:
                for k, unit in enumerate(units, start=1):
                    suffix = f" - Seite {k}" if len(units) > 1 else ""
                    path = unique_path(folder / f"{name}{suffix}.png", used)
                    export_unit_as_png(document, unit, path, optimize)
                    paths.append(path)
            else:
                path = unique_path(folder / f"{name}.pdf", used)
                meta = part_metadata(result.title, result.composer, part, naming) if metadata else None
                export_units_as_pdf(document, units, path, meta, optimize)
                paths.append(path)
            exported.append(ExportedPart(result.title, part, paths))
    finally:
        document.close()
    return exported
