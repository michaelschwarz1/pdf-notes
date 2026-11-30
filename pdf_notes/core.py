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
from .cache import CacheData, OcrCache, file_key, words_from_json, words_to_json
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
    source: str = ""  # kopf | seite | folgeseite | besetzung | unbekannt | manuell | ignoriert
    copy_number: int = 1
    composer: str = ""
    manual: bool = False

    @property
    def needs_review(self) -> bool:
        return self.confidence < REVIEW_THRESHOLD


# Art der Entscheidung je Seite (automatisch ermittelt, in der Prüfansicht änderbar).
START, CONTINUATION, IGNORE, ROSTER = "start", "continuation", "ignore", "roster"


@dataclass
class PageDecision:
    kind: str
    label: Optional[PartLabel] = None  # nur bei START; None = Stimme unbekannt
    source: str = ""
    confidence: float = 0.0
    manual: bool = False

    @classmethod
    def manual_start(cls, label: Optional[PartLabel]) -> "PageDecision":
        return cls(START, label, "manuell", 1.0, manual=True)

    @classmethod
    def manual_kind(cls, kind: str) -> "PageDecision":
        return cls(kind, None, "manuell", 1.0, manual=True)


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
    instruments.add_alias(name)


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


def _read_regions(
    document, indices: List[int], top: float, bottom: float, use_ocr: bool,
    on_progress: Callable[[int], None], store: Dict[str, list],
) -> Dict[int, List[OcrWord]]:
    """Liest einen Seitenstreifen für viele Seiten; OCR läuft parallel in Threads.

    ``store`` ist der Zwischenspeicher dieses Bereichs (Seitenindex -> Wörter) und wird ergänzt.
    """
    results: Dict[int, List[OcrWord]] = {}
    pending: List[int] = []
    for index in indices:
        if str(index) in store:
            results[index] = words_from_json(store[str(index)])
        else:
            words = _embedded_words(document[index], top, bottom)
            info = analyze_words(words) if words else None
            if use_ocr and not (info and (info.label or info.is_roster)):
                pending.append(index)
                continue
            results[index] = words
            store[str(index)] = words_to_json(words)
        on_progress(1)

    batch_size = OCR_WORKERS * 2  # begrenzt die Zahl gleichzeitig gerenderter Bilder im Speicher
    with ThreadPoolExecutor(max_workers=OCR_WORKERS) as pool:
        for start in range(0, len(pending), batch_size):
            batch = pending[start : start + batch_size]
            images = [render_region(document[i], top, bottom) for i in batch]  # PyMuPDF nicht parallel nutzen
            for index, words in zip(batch, pool.map(ocr_words, images)):
                results[index] = words
                store[str(index)] = words_to_json(words)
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
                  progress: Optional[ProgressCallback] = None,
                  store: Optional[CacheData] = None) -> List[PageScan]:
    """Liest Kopfbereiche (und bei Bedarf ganze Seiten). ``store`` wird als Zwischenspeicher ergänzt."""
    store = store if store is not None else {}
    count = len(document) if page_limit is None else min(page_limit, len(document))
    indices = list(range(count))

    # 1. Kopfbereich aller Seiten lesen.
    headers = _read_regions(
        document, indices, 0.0, HEADER_FRACTION, use_ocr,
        _progress_counter(progress, count, "Kopfbereiche"), store.setdefault("header", {}),
    )
    scans = [PageScan(analyze_words(headers[i])) for i in indices]

    # 2. Seiten ohne Stimme im Kopf komplett lesen (Bezeichnung mittig/unten, Besetzungsliste).
    missing = [i for i in indices if not scans[i].header.label and not scans[i].header.is_roster]
    if missing:
        fulls = _read_regions(
            document, missing, 0.0, 1.0, use_ocr,
            _progress_counter(progress, len(missing), "Ganze Seiten"), store.setdefault("full", {}),
        )
        for i in missing:
            scans[i].full = analyze_words(fulls[i])
    return scans


# --- Seiten zu Stimmen zusammensetzen -----------------------------------------


def document_title(scans: Sequence[PageScan], fallback: str) -> str:
    """Mehrheitsentscheid über alle Seiten – einzelne OCR-Ausreißer fallen so heraus.

    ``fallback`` ist der Dateiname. Er gewinnt auch dann, wenn die Mehrheit etwas ganz anderes
    ergibt, der Dateiname aber auf den meisten Seiten im Kopf steht: Verzierte Titelschriften
    liest die OCR jedes Mal anders, ein klar gedruckter Komponistenname würde sonst gewinnen.
    """
    titles = [s.title for s in scans if len(fold(s.title)) >= 3]
    if not titles:
        return fallback
    winner = Counter(fold(t) for t in titles).most_common(1)[0][0]
    title = _tidy_title(Counter(t for t in titles if fold(t) == winner).most_common(1)[0][0])
    if fallback and not _similar(title, fallback):
        target = fold(fallback)
        hits = sum(
            any(_contains_fuzzy(fold(p.text), target, 0.7) for p in s.header.phrases) for s in scans
        )
        if hits >= len(scans) / 2:
            return fallback
    return title


def _similar(a: str, b: str) -> bool:
    return bool(a and b) and SequenceMatcher(None, fold(a), fold(b)).ratio() >= 0.7


def _contains_fuzzy(text: str, target: str, threshold: float = 0.75) -> bool:
    """Kommt ``target`` (gefaltet) ungefähr irgendwo in ``text`` vor? ("Siidbéhmische Polka" ~ Titel)"""
    if len(target) < 4 or len(text) < len(target) * threshold:
        return False
    if target in text:
        return True
    width = len(target)
    return any(
        SequenceMatcher(None, text[start : start + width], target).ratio() >= threshold
        for start in range(0, max(1, len(text) - width + 1))
    )


_CREDITS = re.compile(r"\b(musik|music|arr\.?|arranged|arrangement|bearb\.?|komponist|composed|words|worte)\b",
                      re.I)


def _shows_title(scan: PageScan, title: str) -> bool:
    """Stücktitel oder Urheberangabe ("Musik: …", "Arr.: …", "von …") im Kopfbereich?

    Gesucht wird im ganzen Kopfbereich statt nur in der als Seitentitel gewählten Phrase: Auf Kopien
    wird der Titel oft anders gelesen oder mit Notenrauschen verschmolzen.
    """
    if _similar(scan.title, title) or scan.header.composer:
        return True
    target = fold(title)
    return any(
        _contains_fuzzy(fold(phrase.text), target) or (phrase.conf >= 50 and _CREDITS.search(phrase.text))
        for phrase in scan.header.phrases
    )


def _marker_phrases(scan: PageScan) -> set:
    return {
        fold(p.text) for p in scan.header.phrases
        if p.conf >= 60 and len(fold(p.text)) >= 5 and p is not scan.header.label_phrase
    }


def first_page_markers(scans: Sequence[PageScan], title: str) -> List[str]:
    """Angaben, die auf den meisten ersten Seiten des Stücks stehen (Komponist, Verlag, Tempo …).

    Gelernt aus den Seiten mit sicher erkanntem Titel. Folgeseiten tragen diese Angaben nicht;
    ihre eigenen wiederkehrenden Angaben ("Slow Pop Ballad") stehen nie auf einer Titelseite.
    """
    title_pages = [s for s in scans if _shows_title(s, title)]
    counts: Counter = Counter()
    for scan in title_pages:
        counts.update(_marker_phrases(scan))
    needed = max(3, 0.4 * len(title_pages))
    return [text for text, count in counts.items() if count >= needed]


def has_title(scan: PageScan, title: str, markers: Sequence[str] = ()) -> bool:
    """Trägt die Seite den Kopf einer ersten Seite? Kopien ja, Folgeseiten nein."""
    if _shows_title(scan, title):
        return True
    phrases = _marker_phrases(scan)
    return any(SequenceMatcher(None, p, m).ratio() >= 0.8 for p in phrases for m in markers)


def classify_pages(scans: Sequence[PageScan], title: str) -> List[PageDecision]:
    """Automatische Einordnung jeder Seite: neue Stimme, Folgeseite oder Besetzungsliste."""
    decisions: List[PageDecision] = []
    has_current = False  # gibt es eine Stimme, an die eine Folgeseite angehängt werden kann?
    current_label: Optional[PartLabel] = None
    markers = first_page_markers(scans, title)

    for scan in scans:
        label = scan.label
        page_has_title = has_title(scan, title, markers)
        if scan.is_roster:
            decision = PageDecision(ROSTER, None, "besetzung", 1.0)
        elif label and label.page > 1 and has_current and current_label and label.continues(current_label):
            # Kopfzeile wie "3rd Clarinet - 2": Seite 2 der vorherigen Stimme.
            decision = PageDecision(CONTINUATION, None, "folgeseite", label.score)
        elif label and not page_has_title and has_current and current_label and label.matches(current_label):
            # Gleiche Stimme wie zuvor, aber ohne Stücktitel: Folgeseite, keine Kopie.
            # (Kopien wiederholen den Titel, Folgeseiten meist nur den Instrumentnamen.)
            decision = PageDecision(CONTINUATION, None, "folgeseite", label.score)
        elif label and scan.source == "seite" and not page_has_title and has_current:
            # Instrumentname nur mitten in den Noten, kein Titel: eher Stichnote auf einer Folgeseite.
            decision = PageDecision(CONTINUATION, None, "folgeseite", 0.6)
        elif label:
            confidence = label.score if scan.source == "kopf" else label.score * 0.9
            if label.page > 1 or (not page_has_title and has_current):
                confidence *= 0.7  # Folgeseite ohne passende erste Seite oder Stimme ohne Titel: prüfen
            decision = PageDecision(START, label, scan.source, round(confidence, 2))
        elif has_current and not page_has_title:
            # Weder Stimme noch Stücktitel: zweite/dritte Seite der vorherigen Stimme.
            decision = PageDecision(CONTINUATION, None, "folgeseite", 0.6)
        else:
            decision = PageDecision(START, None, "unbekannt", 0.0)

        if decision.kind == ROSTER:
            has_current, current_label = False, None
        elif decision.kind == START:
            has_current, current_label = True, label
        decisions.append(decision)
    return decisions


def assemble_parts(
    scans: Sequence[PageScan], decisions: Sequence[PageDecision], title: str
) -> Tuple[List[PageAnalysis], List[Part]]:
    """Setzt aus den Seitenentscheidungen die Stimmen samt Dateinamen zusammen."""
    analyses: List[PageAnalysis] = []
    parts: List[Part] = []
    seen: Counter = Counter()
    current: Optional[Part] = None
    current_analysis: Optional[PageAnalysis] = None

    for index, (scan, decision) in enumerate(zip(scans, decisions)):
        page_number = index + 1
        common = dict(raw_text=scan.raw_text, composer=scan.composer, manual=decision.manual)

        if decision.kind == IGNORE:
            analyses.append(PageAnalysis(page_number, title, "", "", "", confidence=1.0, source="ignoriert", **common))
            continue
        if decision.kind == CONTINUATION and current is not None and current_analysis.source != "besetzung":
            current.pages.append(index)
            analyses.append(PageAnalysis(
                page_number, title, current_analysis.instrument, current_analysis.voice, current.name,
                confidence=decision.confidence, source="folgeseite", copy_number=current_analysis.copy_number,
                **common,
            ))
            continue

        folder: Optional[str] = None
        if decision.kind == ROSTER:
            analysis = PageAnalysis(page_number, title, "Besetzungsliste", "", "", confidence=1.0,
                                    source="besetzung", **common)
        elif decision.kind == START and decision.label is not None:
            label = decision.label
            analysis = PageAnalysis(page_number, title, label.display_instrument, label.voice, "",
                                    confidence=decision.confidence, source=decision.source, **common)
            folder = label.instrument
        else:  # unbekannte Stimme oder Folgeseite ohne Vorgänger
            analysis = PageAnalysis(page_number, title, "Unbekannt", "", "",
                                    confidence=0.0, source="unbekannt", **common)

        name = build_output_name(title, analysis.instrument, analysis.voice)
        if analysis.source == "unbekannt":
            name = f"{name} - Seite {page_number}"
        seen[name] += 1
        analysis.copy_number = seen[name]
        if analysis.copy_number > 1:
            name = f"{name} ({analysis.copy_number})"
        analysis.output_name = name

        current, current_analysis = Part(name, [index], folder, analysis.copy_number), analysis
        parts.append(current)
        analyses.append(analysis)
    return analyses, parts


def build_parts(scans: Sequence[PageScan], title: str) -> Tuple[List[PageAnalysis], List[Part]]:
    return assemble_parts(scans, classify_pages(scans, title), title)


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
                 group_by_instrument: bool = False) -> None:
    root.mkdir(parents=True, exist_ok=True)
    extension = "png" if str(export_format).lower() == "png" else "pdf"
    for part in parts:
        folder = root / _sanitize_component(part.folder, part.folder) if group_by_instrument and part.folder else root
        folder.mkdir(parents=True, exist_ok=True)
        if extension == "pdf":
            export_pages_as_pdf(document, part.pages, folder / f"{part.name}.pdf")
        else:
            for k, index in enumerate(part.pages, start=1):
                suffix = f" - Seite {k}" if len(part.pages) > 1 else ""
                export_page_as_png(document[index], folder / f"{part.name}{suffix}.png")


# --- Hauptablauf -------------------------------------------------------------


@dataclass
class DocumentResult:
    """Analyse eines PDFs. Die Entscheidungen je Seite können vor dem Export geändert werden."""

    path: Path
    scans: List[PageScan]
    title: str
    decisions: List[PageDecision]

    def assemble(self) -> Tuple[List[PageAnalysis], List[Part]]:
        return assemble_parts(self.scans, self.decisions, self.title)


def _cache_settings(use_ocr: bool) -> str:
    from .ocr import configure_ocr

    return f"{HEADER_FRACTION}|{use_ocr}|{configure_ocr().languages}"


def analyze_pdf(
    pdf_path: str | Path,
    page_limit: int | None = None,
    use_ocr: bool = True,
    progress: Optional[ProgressCallback] = None,
    cache: Optional[OcrCache] = None,
) -> DocumentResult:
    import fitz  # type: ignore

    key = file_key(pdf_path, _cache_settings(use_ocr)) if cache else ""
    store = cache.load(key) if cache else {}
    document = fitz.open(pdf_path)
    try:
        scans = scan_document(document, page_limit, use_ocr, progress, store)
    finally:
        document.close()
    if cache:
        cache.save(key, store)
    title = document_title(scans, fallback=Path(pdf_path).stem)
    return DocumentResult(Path(pdf_path), scans, title, classify_pages(scans, title))


def export_document(
    result: DocumentResult,
    export_dir: str | Path,
    export_format: str = "pdf",
    group_by_title: bool = False,
    group_by_instrument: bool = False,
    skip_copies: bool = False,
) -> int:
    """Exportiert alle Stimmen eines Dokuments; liefert die Zahl der exportierten Stimmen."""
    import fitz  # type: ignore

    _, parts = result.assemble()
    if skip_copies:
        parts = [p for p in parts if p.copy_number == 1]
    document = fitz.open(result.path)
    try:
        root = export_root(export_dir, result.title, group_by_title)
        export_parts(document, parts, root, export_format, group_by_instrument)
    finally:
        document.close()
    return len(parts)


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
    cache: Optional[OcrCache] = None,
) -> List[PageAnalysis]:
    """Analysieren und direkt exportieren, ohne Prüfschritt (z. B. für Skripte und den Selbsttest)."""
    for name in custom_instruments or []:
        register_instrument(name)
    result = analyze_pdf(pdf_path, page_limit, ocr_if_empty, progress, cache)
    if export_dir is not None:
        export_document(result, export_dir, export_format, group_by_title, group_by_instrument, skip_copies)
    return result.assemble()[0]
