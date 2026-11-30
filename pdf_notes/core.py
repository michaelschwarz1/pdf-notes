from __future__ import annotations

import os
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import instruments
from .instruments import PartLabel, fold
from .layout import HeaderInfo, analyze_words
from .ocr import OcrWord, ocr_words, render_region

HEADER_FRACTION = 0.22  # oberer Seitenanteil, in dem Titel und Stimme fast immer stehen
REVIEW_THRESHOLD = 0.85  # darunter wird eine Seite in der Ausgabe zur Prüfung markiert
OCR_WORKERS = max(1, min(4, (os.cpu_count() or 2) // 2))

ProgressCallback = Callable[[int, int, str], None]


@dataclass
class PageAnalysis:
    page_number: int
    title: str
    instrument: str
    voice: str
    output_name: str
    raw_text: str
    confidence: float = 0.0
    source: str = ""  # kopf | seite | folgeseite | besetzung | unbekannt
    copy_number: int = 1
    composer: str = ""

    @property
    def needs_review(self) -> bool:
        return self.confidence < REVIEW_THRESHOLD


@dataclass
class PageScan:
    header: HeaderInfo
    full: Optional[HeaderInfo] = None

    @property
    def label(self) -> Optional[PartLabel]:
        if self.header.label:
            return self.header.label
        return self.full.label if self.full else None

    @property
    def source(self) -> str:
        return "kopf" if self.header.label else "seite"

    @property
    def is_roster(self) -> bool:
        return self.header.is_roster or bool(self.full and self.full.is_roster)

    @property
    def title(self) -> str:
        return self.header.title or (self.full.title if self.full else "")

    @property
    def composer(self) -> str:
        return self.header.composer or (self.full.composer if self.full else "")

    @property
    def raw_text(self) -> str:
        return "\n".join(p.text for p in (self.full or self.header).phrases)


@dataclass
class Part:
    name: str
    pages: List[int] = field(default_factory=list)
    folder: Optional[str] = None
    copy_number: int = 1


def format_voice(voice: str) -> str:
    if not voice:
        return ""
    return "+".join(f"{v}." for v in voice.split("+")) + " Stimme"


def build_output_name(title: str, instrument: str, voice: str = "") -> str:
    parts = [
        _sanitize_component(title, default="Unbekanntes Werk"),
        _sanitize_component(instrument, default="Unbekannt"),
    ]
    if voice:
        parts.append(_sanitize_component(format_voice(voice), default=""))
    return " - ".join(part for part in parts if part)


def _sanitize_component(value: str, default: str) -> str:
    cleaned = re.sub(r"[^\wÄÖÜäöüß\-+ .()'’]+", "", value or "").strip(" .")
    return cleaned or default


def _tidy_title(title: str) -> str:
    """"BUGLER’S HOLIDAY" -> "Bugler’s Holiday"; gemischte Schreibweise bleibt unverändert."""
    if title.isupper() and len(title) > 3:
        return " ".join(word[:1] + word[1:].lower() for word in title.split())
    return title


def register_instrument(name: str) -> None:
    """Ergänzt den Katalog um ein eigenes Instrument (Eingabe in der Oberfläche)."""
    name = name.strip()
    if fold(name) and fold(name) not in {alias for alias, _ in instruments.ALIASES}:
        instruments.ALIASES.append((fold(name), name))


# --- Seiten lesen ------------------------------------------------------------


def _embedded_words(page, top: float, bottom: float) -> List[OcrWord]:
    """Wörter aus einer eingebetteten Textebene (digitale PDFs) – schneller und genauer als OCR."""
    rect = page.rect
    y_min, y_max = rect.y0 + rect.height * top, rect.y0 + rect.height * bottom
    return [
        OcrWord(w[4], w[0], w[1], w[2], w[3], 100.0)
        for w in page.get_text("words")
        if w[4].strip() and y_min <= (w[1] + w[3]) / 2 <= y_max
    ]


def _scan_regions(
    document, indices: List[int], top: float, bottom: float, use_ocr: bool, on_progress: Callable[[int], None]
) -> Dict[int, HeaderInfo]:
    """Analysiert einen Seitenstreifen für viele Seiten; OCR läuft parallel in Threads."""
    results: Dict[int, HeaderInfo] = {}
    pending: List[int] = []
    for index in indices:
        words = _embedded_words(document[index], top, bottom)
        info = analyze_words(words) if words else None
        if info is not None and (info.label or info.is_roster):
            results[index] = info
        elif use_ocr:
            pending.append(index)
            continue
        else:
            results[index] = info or HeaderInfo(phrases=[])
        on_progress(1)

    batch_size = OCR_WORKERS * 2  # begrenzt die Zahl gleichzeitig gerenderter Bilder im Speicher
    with ThreadPoolExecutor(max_workers=OCR_WORKERS) as pool:
        for start in range(0, len(pending), batch_size):
            batch = pending[start : start + batch_size]
            images = [render_region(document[i], top, bottom) for i in batch]  # PyMuPDF nicht parallel nutzen
            for index, words in zip(batch, pool.map(ocr_words, images)):
                results[index] = analyze_words(words)
            on_progress(len(batch))
    return results


def _progress_counter(progress: Optional[ProgressCallback], total: int, message: str) -> Callable[[int], None]:
    done = 0

    def step(n: int) -> None:
        nonlocal done
        done += n
        if progress:
            progress(done, total, message)

    return step


def scan_document(document, page_limit: int | None = None, use_ocr: bool = True,
                  progress: Optional[ProgressCallback] = None) -> List[PageScan]:
    count = len(document) if page_limit is None else min(page_limit, len(document))
    indices = list(range(count))

    # 1. Kopfbereich aller Seiten lesen.
    headers = _scan_regions(
        document, indices, 0.0, HEADER_FRACTION, use_ocr, _progress_counter(progress, count, "Kopfbereiche")
    )
    scans = [PageScan(headers[i]) for i in indices]

    # 2. Seiten ohne Stimme im Kopf komplett lesen (Bezeichnung mittig/unten, Besetzungsliste).
    missing = [i for i in indices if not scans[i].header.label and not scans[i].header.is_roster]
    if missing:
        fulls = _scan_regions(
            document, missing, 0.0, 1.0, use_ocr, _progress_counter(progress, len(missing), "Ganze Seiten")
        )
        for i in missing:
            scans[i].full = fulls[i]
    return scans


# --- Seiten zu Stimmen zusammensetzen -----------------------------------------


def document_title(scans: Sequence[PageScan], fallback: str) -> str:
    """Mehrheitsentscheid über alle Seiten – einzelne OCR-Ausreißer fallen so heraus."""
    titles = [s.title for s in scans if len(fold(s.title)) >= 3]
    if not titles:
        return fallback
    winner = Counter(fold(t) for t in titles).most_common(1)[0][0]
    return _tidy_title(Counter(t for t in titles if fold(t) == winner).most_common(1)[0][0])


def _similar(a: str, b: str) -> bool:
    return bool(a and b) and SequenceMatcher(None, fold(a), fold(b)).ratio() >= 0.7


def build_parts(scans: Sequence[PageScan], title: str) -> Tuple[List[PageAnalysis], List[Part]]:
    analyses: List[PageAnalysis] = []
    parts: List[Part] = []
    seen: Counter = Counter()
    current: Optional[Part] = None
    current_analysis: Optional[PageAnalysis] = None
    current_label: Optional[PartLabel] = None

    def continue_current(index: int, scan: PageScan, confidence: float) -> None:
        current.pages.append(index)
        analyses.append(PageAnalysis(
            index + 1, title, current_analysis.instrument, current_analysis.voice, current.name,
            scan.raw_text, confidence, "folgeseite", current_analysis.copy_number, scan.composer,
        ))

    for index, scan in enumerate(scans):
        page_number = index + 1
        label = scan.label
        folder: Optional[str] = None
        has_current = current is not None and current_analysis is not None and current_analysis.source != "besetzung"

        if scan.is_roster:
            analysis = PageAnalysis(page_number, title, "Besetzungsliste", "", "", scan.raw_text, 1.0, "besetzung")
        elif label and label.page > 1 and has_current and current_label and label.continues(current_label):
            # Kopfzeile wie "3rd Clarinet - 2": Seite 2 der vorherigen Stimme.
            continue_current(index, scan, label.score)
            continue
        elif label:
            confidence = label.score if scan.source == "kopf" else label.score * 0.9
            if label.page > 1:
                confidence *= 0.7  # Folgeseite ohne passende erste Seite: bitte prüfen
            analysis = PageAnalysis(
                page_number, title, label.display_instrument, label.voice, "", scan.raw_text,
                round(confidence, 2), scan.source, composer=scan.composer,
            )
            folder = label.instrument
        elif has_current and not _similar(scan.title, title):
            # Weder Stimme noch Stücktitel: zweite/dritte Seite der vorherigen Stimme.
            continue_current(index, scan, 0.6)
            continue
        else:
            analysis = PageAnalysis(page_number, title, "Unbekannt", "", "", scan.raw_text, 0.0, "unbekannt")

        name = build_output_name(title, analysis.instrument, analysis.voice)
        if analysis.source == "unbekannt":
            name = f"{name} - Seite {page_number}"
        seen[name] += 1
        analysis.copy_number = seen[name]
        if analysis.copy_number > 1:
            name = f"{name} ({analysis.copy_number})"
        analysis.output_name = name

        current, current_analysis = Part(name, [index], folder, analysis.copy_number), analysis
        current_label = label if analysis.source in ("kopf", "seite") else None
        parts.append(current)
        analyses.append(analysis)
    return analyses, parts


# --- Export ------------------------------------------------------------------


def export_pages_as_pdf(document, page_indices: Sequence[int], output_path: str | Path) -> None:
    import fitz  # type: ignore

    new_document = fitz.open()
    for index in page_indices:
        new_document.insert_pdf(document, from_page=index, to_page=index)
    new_document.save(output_path)
    new_document.close()


def export_page_as_png(page, output_path: str | Path) -> None:
    import fitz  # type: ignore

    page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False).save(output_path)


def export_root(export_dir: str | Path, title: str, group_by_title: bool) -> Path:
    """Zielordner eines Stücks: direkt im Export-Ordner oder in einem Unterordner mit dem Stücktitel."""
    root = Path(export_dir)
    return root / _sanitize_component(title, default="Unbekanntes Werk") if group_by_title else root


def export_parts(document, parts: Sequence[Part], root: Path, export_format: str = "pdf",
                 group_by_instrument: bool = False, skip_copies: bool = False) -> None:
    root.mkdir(parents=True, exist_ok=True)
    extension = "png" if str(export_format).lower() == "png" else "pdf"
    for part in parts:
        if skip_copies and part.copy_number > 1:
            continue
        folder = root / _sanitize_component(part.folder, part.folder) if group_by_instrument and part.folder else root
        folder.mkdir(parents=True, exist_ok=True)
        if extension == "pdf":
            export_pages_as_pdf(document, part.pages, folder / f"{part.name}.pdf")
        else:
            for k, index in enumerate(part.pages, start=1):
                suffix = f" - Seite {k}" if len(part.pages) > 1 else ""
                export_page_as_png(document[index], folder / f"{part.name}{suffix}.png")


# --- Hauptablauf -------------------------------------------------------------


def extract_from_pdf(
    pdf_path: str | Path,
    page_limit: int | None = None,
    ocr_if_empty: bool = True,
    export_dir: str | Path | None = None,
    export_format: str = "pdf",
    custom_instruments: Sequence[str] | None = None,
    group_by_instrument: bool = False,
    skip_copies: bool = False,
    progress: Optional[ProgressCallback] = None,
    group_by_title: bool = False,
) -> List[PageAnalysis]:
    try:
        import fitz  # type: ignore
    except ImportError as exc:  # pragma: no cover - depends on runtime environment
        raise RuntimeError("PyMuPDF is required to extract PDF text. Install it via requirements.txt.") from exc

    for name in custom_instruments or []:
        register_instrument(name)

    document = fitz.open(pdf_path)
    try:
        scans = scan_document(document, page_limit, ocr_if_empty, progress)
        title = document_title(scans, fallback=Path(pdf_path).stem)
        analyses, parts = build_parts(scans, title)
        if export_dir is not None:
            root = export_root(export_dir, title, group_by_title)
            export_parts(document, parts, root, export_format, group_by_instrument, skip_copies)
        return analyses
    finally:
        document.close()
