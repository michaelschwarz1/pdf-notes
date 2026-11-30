from __future__ import annotations

import os
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import instruments
from .instruments import PartLabel, fold
from .cache import CacheData, OcrCache, file_key, words_from_json, words_to_json
from .layout import HeaderInfo, analyze_words, running_header_label
from .ocr import OcrWord, ocr_words, render_region, staff_lines_horizontal
from .regions import find_regions, is_multi_part_header
from .spreads import Spread, find_spread
from .fitzlock import FITZ_LOCK
from .sources import Source, open_document
from .export import export_document, export_root, unique_path  # noqa: F401 (Teil der API)

HEADER_FRACTION = 0.22  # oberer Seitenanteil, in dem Titel und Stimme fast immer stehen
REVIEW_THRESHOLD = 0.85  # darunter wird eine Seite in der Ausgabe zur Prüfung markiert
# Tesseract-Prozesse gleichzeitig. Die Seiten-OCR nutzt kaum mehr als einen Kern, daher fast alle Kerne
# belegen (zwei bleiben für Rendern und Oberfläche frei); über 12 bringt kaum noch etwas.
OCR_WORKERS = max(1, min(12, (os.cpu_count() or 2) - 2))
OCR_DPI = 300
REGION_HEADER_FRACTION = 0.35  # Kopfbereich eines Seitenbereichs (halbe/viertel Seiten sind niedriger)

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
    page_label: str = ""  # "3" oder "3 oben links", wenn eine Seite mehrere Stimmen enthält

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


Clip = Tuple[float, float, float, float]  # Seitenbereich in Punkt (x0, y0, x1, y1)


@dataclass
class PageScan:
    """Eine Einheit für Zuordnung und Export: eine ganze Seite oder ein Bereich davon."""

    header: HeaderInfo
    full: Optional[HeaderInfo] = None
    page_index: int = 0
    region: str = ""  # "", "links", "oben rechts", …
    clip: Optional[Clip] = None  # None = ganze Seite
    rotation: int = 0  # zusätzliche Drehung in Grad, mit der die Seite aufrecht steht (wie Matrix.prerotate)
    weak_region: bool = False  # Bereich nur aus Bezeichnungen untereinander erschlossen: prüfen

    @property
    def page_label(self) -> str:
        return f"{self.page_index + 1} {self.region}".strip()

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
    def running_title(self) -> str:
        return self.header.running_title or (self.full.running_title if self.full else "")

    @property
    def composer(self) -> str:
        return self.header.composer or (self.full.composer if self.full else "")

    @property
    def raw_text(self) -> str:
        return "\n".join(p.text for p in (self.full or self.header).phrases)


@dataclass
class Part:
    name: str  # Standardname (Prüfansicht); beim Export gilt die Dateinamen-Vorlage
    pages: List[int] = field(default_factory=list)
    folder: Optional[str] = None
    copy_number: int = 1
    label: Optional[PartLabel] = None  # Merkmale der Stimme; None bei Besetzungsliste/unbekannt
    kind: str = "part"  # part | roster | unknown
    page_label: str = ""  # erste Seite, z. B. "3 oben links"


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


def _page(document, index: int):
    """Seite laden (PyMuPDF ist nicht threadsicher, siehe ``fitzlock``)."""
    with FITZ_LOCK:
        return document[index]


def _page_rect(document, index: int):
    with FITZ_LOCK:
        return document[index].rect


def _embedded_words(page, top: float, bottom: float) -> List[OcrWord]:
    """Wörter aus einer eingebetteten Textebene (digitale PDFs) – schneller und genauer als OCR."""
    with FITZ_LOCK:
        rect = page.rect
        raw = page.get_text("words")
    y_min, y_max = rect.y0 + rect.height * top, rect.y0 + rect.height * bottom
    return [
        OcrWord(w[4], w[0], w[1], w[2], w[3], 100.0)
        for w in raw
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
            words = _embedded_words(_page(document, index), top, bottom)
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
            images = [render_region(_page(document, i), top, bottom, dpi=OCR_DPI) for i in batch]  # je Seite gesperrt
            for index, words in zip(batch, pool.map(ocr_words, images)):
                words = _to_page_points(words, _page_rect(document, index), top)
                results[index] = words
                store[str(index)] = words_to_json(words)
            on_progress(len(batch))
    return results


def _to_page_points(words: List[OcrWord], rect, top: float) -> List[OcrWord]:
    """OCR liefert Pixel des gerenderten Streifens; umgerechnet in Seitenkoordinaten (Punkt)."""
    scale = 72 / OCR_DPI
    dy = rect.y0 + rect.height * top
    return [
        OcrWord(w.text, rect.x0 + w.x0 * scale, dy + w.y0 * scale, rect.x0 + w.x1 * scale, dy + w.y1 * scale, w.conf)
        for w in words
    ]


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
                  store: Optional[CacheData] = None, full_pages: bool = False,
                  split_spreads: bool = True) -> List[PageScan]:
    """Liest Kopfbereiche (und bei Bedarf ganze Seiten). ``store`` wird als Zwischenspeicher ergänzt.

    ``split_spreads``: Doppelseiten (zwei Hochformat-Seiten auf einem Querformat-Blatt) als linke und
    rechte Seite behandeln.
    """
    store = store if store is not None else {}
    with FITZ_LOCK:
        pages = len(document)
    count = pages if page_limit is None else min(page_limit, pages)
    indices = list(range(count))
    spreads = _find_spreads(document, indices, store) if split_spreads else {}

    # 1. Kopfbereich aller Seiten lesen.
    headers = _read_regions(
        document, indices, 0.0, HEADER_FRACTION, use_ocr,
        _progress_counter(progress, count, "Kopfbereiche"), store.setdefault("header", {}),
    )
    header_infos = {i: analyze_words(headers[i]) for i in indices}

    # 2. Ganze Seite lesen, wenn im Kopf keine Stimme steht (Bezeichnung mittig/unten, Besetzungsliste)
    #    oder wenn derselbe Titel mehrfach im Kopf steht (mehrere Stimmen auf einer Seite).
    multi = {i for i in indices if is_multi_part_header(header_infos[i].phrases, _page_rect(document, i).width)}
    if full_pages:  # Option "Ganze Seiten lesen": auch Stimmen untereinander finden
        multi = set(indices)
    multi -= set(spreads)  # Doppelseiten werden an der Mitte geteilt, nicht nach Ankern
    missing = [i for i in indices
               if i in multi or i in spreads or not (header_infos[i].label or header_infos[i].is_roster)]
    fulls: Dict[int, List[OcrWord]] = {}
    if missing:
        fulls = _read_regions(
            document, missing, 0.0, 1.0, use_ocr,
            _progress_counter(progress, len(missing), "Ganze Seiten"), store.setdefault("full", {}),
        )

    scans: List[PageScan] = []
    for i in indices:
        rect = _page_rect(document, i)
        if i in spreads:
            scans.extend(_spread_scans(i, rect, spreads[i], fulls[i]))
            continue
        regions = find_regions(fulls[i], rect.width, rect.height, allow_stacked=full_pages) if i in multi else []
        if not regions:
            full = analyze_words(fulls[i]) if i in fulls else None
            scans.append(PageScan(header_infos[i], full, page_index=i))
            continue
        for region in regions:
            words = [w for w in fulls[i] if region.contains(w)]
            header_limit = region.y0 + (region.y1 - region.y0) * REGION_HEADER_FRACTION
            header = analyze_words([w for w in words if w.cy < header_limit])
            clip = (rect.x0 + region.x0, rect.y0 + region.y0, rect.x0 + region.x1, rect.y0 + region.y1)
            scans.append(PageScan(header, analyze_words(words), page_index=i, region=region.name, clip=clip,
                                  weak_region=region.weak))

    # 3. Seiten ohne jede Angabe könnten gedreht eingescannt sein.
    if use_ocr:
        suspects = [k for k, scan in enumerate(scans) if _looks_unreadable(scan)]
        step = _progress_counter(progress, len(suspects), "Drehung prüfen")
        rotations = store.setdefault("rotation", {})
        for k in suspects:
            scans[k] = _rotated_scan(document, scans[k], rotations)
            step(1)
    return scans


def _find_spreads(document, indices: List[int], store: CacheData) -> Dict[int, Spread]:
    """Doppelseiten erkennen; das Ergebnis je Seite kommt in den Zwischenspeicher."""
    known = store.setdefault("spreads", {})
    result: Dict[int, Spread] = {}
    for i in indices:
        key = str(i)
        if key not in known:
            spread = find_spread(_page(document, i))
            known[key] = spread.to_json() if spread else None
        spread = Spread.from_json(known[key])
        if spread is not None:
            result[i] = spread
    return result


def _spread_scans(index: int, rect, spread: Spread, words: List[OcrWord]) -> List[PageScan]:
    """Linke und rechte Seite einer Doppelseite; eine leere Hälfte entfällt."""
    split = rect.width * spread.split
    halves = (("links", 0.0, split, spread.left_blank), ("rechts", split, rect.width, spread.right_blank))
    scans = []
    for name, x0, x1, blank in halves:
        if blank:
            continue
        half = [w for w in words if x0 <= (w.x0 + w.x1) / 2 < x1]
        header = analyze_words([w for w in half if w.cy < rect.height * HEADER_FRACTION])
        clip = (rect.x0 + x0, rect.y0, rect.x0 + x1, rect.y1)
        scans.append(PageScan(header, analyze_words(half), page_index=index, region=name, clip=clip))
    return scans


def _looks_unreadable(scan: PageScan) -> bool:
    """Keine Stimmbezeichnung gefunden. (Der Titel zählt nicht: Auf kopfstehenden Seiten liest die
    OCR oft Bruchstücke, die wie ein Titel aussehen.)"""
    return scan.clip is None and not (scan.label or scan.is_roster)


def _text_score(words: List[OcrWord]) -> int:
    """Zahl gut lesbarer Wörter: Maß dafür, ob eine Seite in dieser Lage richtig herum steht."""
    return sum(1 for w in words if w.conf >= 75 and sum(ch.isalpha() for ch in w.text) >= 3)


def _read_rotated(page, angle: int, top: float, bottom: float) -> List[OcrWord]:
    """OCR in gedrehter Ansicht; Koordinaten in Punkt der gedrehten Ansicht."""
    image = render_region(page, top, bottom, dpi=OCR_DPI, rotate=angle)
    scale = 72 / OCR_DPI
    with FITZ_LOCK:
        rect = page.rect
    view_height = (rect.width if angle % 180 else rect.height)
    dy = view_height * top
    return [OcrWord(w.text, w.x0 * scale, dy + w.y0 * scale, w.x1 * scale, dy + w.y1 * scale, w.conf)
            for w in ocr_words(image)]


def detect_rotation(page, current_header: List[OcrWord]) -> int:
    """Drehung (Grad), mit der die Seite aufrecht steht; 0 = Seite steht richtig.

    Notenlinien verraten hoch/quer; ob eine Seite kopfüber steht, entscheidet die Kopfzeile, die in
    der richtigen Lage deutlich mehr lesbaren Text liefert. (Tesseracts eigene Lageerkennung ist bei
    Noten unzuverlässig: zu wenig Text, zu viel Notenbild.)
    """
    if staff_lines_horizontal(page):
        candidates, baseline = [180], _text_score(current_header)
    else:
        candidates, baseline = [90, 270], -1  # Linien senkrecht: sicher gedreht, nur die Richtung offen
    best_angle, best_score = 0, baseline
    for angle in candidates:
        score = _text_score(_read_rotated(page, angle, 0.0, HEADER_FRACTION))
        if score > best_score:
            best_angle, best_score = angle, score
    if best_angle == 180 and best_score < max(3, 2 * baseline):
        return 0  # kopfüber nur bei klarem Vorsprung
    return best_angle


def _rotated_scan(document, scan: PageScan, rotations: Dict[str, int]) -> PageScan:
    page = _page(document, scan.page_index)
    key = str(scan.page_index)
    if key not in rotations:
        header_words = [w for p in scan.header.phrases for w in p.words]
        rotations[key] = detect_rotation(page, header_words)
    angle = rotations[key]
    if not angle:
        return scan
    header = analyze_words(_read_rotated(page, angle, 0.0, HEADER_FRACTION))
    full = analyze_words(_read_rotated(page, angle, 0.0, 1.0)) if not header.label else None
    return PageScan(header, full, page_index=scan.page_index, rotation=angle)


# --- Seiten von Hand drehen ---------------------------------------------------


def can_rotate(scan: PageScan) -> bool:
    """Nur ganze Seiten lassen sich drehen; Bereiche einer geteilten Seite nicht."""
    return scan.clip is None


def read_page_rotated(document, scan: PageScan, angle: int) -> PageScan:
    """Ganze Seite in der Lage ``angle`` (Grad, im Uhrzeigersinn wie ``Matrix.prerotate``) neu lesen."""
    angle %= 360
    page = _page(document, scan.page_index)
    header = analyze_words(_read_rotated(page, angle, 0.0, HEADER_FRACTION))
    full = analyze_words(_read_rotated(page, angle, 0.0, 1.0)) if not (header.label or header.is_roster) else None
    return PageScan(header, full, page_index=scan.page_index, rotation=angle)


def replace_scan(result: "DocumentResult", index: int, scan: PageScan) -> None:
    """Neu gelesene Seite einsetzen. Automatische Zuordnungen werden neu bestimmt, manuelle bleiben."""
    result.scans[index] = drop_title_labels([scan], result.title)[0]
    fresh = classify_pages(result.scans, result.title)
    result.decisions = [old if old.manual else fresh[j] for j, old in enumerate(result.decisions)]


def apply_rotations(result: "DocumentResult", rotations: Dict[int, int]) -> int:
    """Gemerkte Drehungen (Seitenindex → Grad) anwenden; liefert die Zahl der neu gelesenen Seiten."""
    todo = [(k, rotations[s.page_index] % 360) for k, s in enumerate(result.scans)
            if s.page_index in rotations and can_rotate(s) and s.rotation != rotations[s.page_index] % 360]
    if not todo:
        return 0
    document = open_document(result.source)
    try:
        for k, angle in todo:
            replace_scan(result, k, read_page_rotated(document, result.scans[k], angle))
    finally:
        with FITZ_LOCK:
            document.close()
    return len(todo)


# --- Seiten zu Stimmen zusammensetzen -----------------------------------------


def document_title(scans: Sequence[PageScan], fallback: str) -> str:
    """Mehrheitsentscheid über alle Seiten – einzelne OCR-Ausreißer fallen so heraus.

    ``fallback`` ist der Dateiname. Er gewinnt auch dann, wenn die Mehrheit etwas ganz anderes
    ergibt, der Dateiname aber auf den meisten Seiten im Kopf steht: Verzierte Titelschriften
    liest die OCR jedes Mal anders, ein klar gedruckter Komponistenname würde sonst gewinnen.
    """
    # Die laufende Kopfzeile ("Der Lindenbaum / 1. Horn") ist klein und klar gedruckt, der große
    # Titel dagegen oft verziert oder mit einem Logo verschmolzen: Sie hat Vorrang.
    titles = [s.running_title for s in scans if len(fold(s.running_title)) >= 3] or         [s.title for s in scans if len(fold(s.title)) >= 3]
    if not titles:
        return fallback
    winner = Counter(fold(t) for t in titles).most_common(1)[0][0]
    spellings = Counter(t for t in titles if fold(t) == winner)
    title = spellings.most_common(1)[0][0]
    # "DerLindenbaum" ist ein OCR-Fehler: Eine Schreibweise, die sich nur durch Wortabstände unterscheidet
    # und keine Bruchstücke enthält ("Lassus Tr omb one"), hat Vorrang.
    for spelling in spellings:
        words = spelling.split()
        if spelling.replace(" ", "") == title.replace(" ", "") and len(words) > len(title.split())                 and all(len(w) >= 3 for w in words):
            title = spelling
    title = _tidy_title(title)
    # Ein verkürzter Dateiname ("Bugler.pdf" für "Bugler's Holiday") darf den Titel nicht ersetzen.
    # Ebenso wenig ein Dateiname, der mit dem Titel beginnt ("Der Lindenbaum_Horn" für "Der Lindenbaum").
    if fallback and not _similar(title, fallback) and not _contains_fuzzy(fold(title), fold(fallback), 0.85)             and not (len(fold(title)) >= 4 and fold(fallback).startswith(fold(title))):
        target = fold(fallback)
        hits = sum(
            any(_contains_fuzzy(fold(p.text), target, 0.7) for p in s.header.phrases) for s in scans
        )
        if hits >= len(scans) / 2:
            return fallback
    return title


def title_read_as_label(scans: Sequence[PageScan]) -> str:
    """Dieselbe "Stimmbezeichnung" mit fremden Wörtern ("Lassus Trombone") auf mindestens der Hälfte
    der Seiten ist der Stücktitel. Findet ihn auch, wenn der Dateiname nicht weiterhilft."""
    texts = [s.header.label_phrase.text for s in scans
             if s.header.label_phrase is not None and len(fold("".join(instruments.foreign_words(
                 s.header.label_phrase.text)))) >= 4]
    if not texts:
        return ""
    winner, count = Counter(fold(t) for t in texts).most_common(1)[0]
    if count < max(2, len(scans) / 2):
        return ""
    return _tidy_title(Counter(t for t in texts if fold(t) == winner).most_common(1)[0][0])


def drop_title_labels(scans: Sequence[PageScan], title: str) -> List[PageScan]:
    """Enthält der Stücktitel einen Instrumentnamen ("Lassus Trombone"), wird er sonst auf jeder Seite
    als Stimmbezeichnung gelesen – er steht ja über der echten ("Oboe"). Solche Seiten werden ohne
    den Titel als Bezeichnung neu ausgewertet.

    Verglichen wird nur der Titelteil ohne Instrument ("Lassus"): "1st Trombone" bleibt eine Stimme.
    """
    rest = fold("".join(instruments.foreign_words(title)))
    if len(rest) < 4:
        return list(scans)  # kein Instrument im Titel, oder der Titel ist praktisch nur ein Instrumentname

    def is_title(phrase) -> bool:
        return _contains_fuzzy(fold(phrase.text), rest, 0.8)

    def title_fragment(info: HeaderInfo) -> bool:
        """Teil des Titels ("a Trombone" für "Lassus Trombone"), deutlich größer als eine andere
        Bezeichnung auf der Seite ("3rd F Horn"): Das ist die Titelzeile, nicht die Stimme."""
        phrase = info.label_phrase
        if not _contains_fuzzy(fold(title), fold(phrase.text), 0.8):
            return False
        return any(other is not phrase and other.height * 1.8 <= phrase.height and other.conf >= 60
                   and instruments.parse_part_label(other.text) is not None for other in info.phrases)

    def redo(info: Optional[HeaderInfo]) -> Optional[HeaderInfo]:
        if info is None or info.label_phrase is None:
            return info
        if is_title(info.label_phrase):
            return analyze_words([w for p in info.phrases for w in p.words], not_label=is_title)
        if title_fragment(info):
            fragment = fold(info.label_phrase.text)
            return analyze_words([w for p in info.phrases for w in p.words],
                                 not_label=lambda p: is_title(p) or fold(p.text) == fragment)
        return info

    return [replace(scan, header=redo(scan.header), full=redo(scan.full)) for scan in scans]


def document_composer(scans: Sequence[PageScan]) -> str:
    """Häufigste Komponistenangabe ("von …", unter "Musik:") über alle Seiten."""
    names = [s.composer.strip(" ,.;/") for s in scans if len(fold(s.composer)) >= 4]
    if not names:
        return ""
    winner = Counter(fold(n) for n in names).most_common(1)[0][0]
    return Counter(n for n in names if fold(n) == winner).most_common(1)[0][0]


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
        if running_header_label(phrase.text) is None  # "Titel / Stimme" steht gerade auf Folgeseiten
    )


def _marker_phrases(scan: PageScan) -> set:
    return {
        fold(p.text) for p in scan.header.phrases
        if p.conf >= 60 and len(fold(p.text)) >= 5 and p is not scan.header.label_phrase
        and running_header_label(p.text) is None  # laufende Kopfzeilen stehen auch auf Folgeseiten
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


def _spread_labels(scans: Sequence[PageScan], title: str, markers: Sequence[str]) -> Dict[int, PartLabel]:
    """Linke Hälfte einer Doppelseite: Stimme aus der laufenden Kopfzeile der rechten Hälfte.

    Trägt die rechte Hälfte keinen Titel, aber "Titel / Stimme", ist sie Seite 2 derselben Stimme. Die
    kleine Bezeichnung auf Seite 1 liest die OCR oft falsch, oder eine Stichnote ("25 E-Baß") gewinnt.
    """
    result: Dict[int, PartLabel] = {}
    for k in range(len(scans) - 1):
        left, right = scans[k], scans[k + 1]
        if (left.page_index != right.page_index or left.region != "links" or right.region != "rechts"
                or not right.running_title or right.label is None or has_title(right, title, markers)):
            continue
        result[k] = right.label
    return result


def classify_pages(scans: Sequence[PageScan], title: str) -> List[PageDecision]:
    """Automatische Einordnung jeder Seite: neue Stimme, Folgeseite oder Besetzungsliste."""
    decisions: List[PageDecision] = []
    has_current = False  # gibt es eine Stimme, an die eine Folgeseite angehängt werden kann?
    current_label: Optional[PartLabel] = None
    markers = first_page_markers(scans, title)
    spread_labels = _spread_labels(scans, title, markers)

    for k, scan in enumerate(scans):
        label = spread_labels.get(k, scan.label)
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
            from_header = scan.source == "kopf" or k in spread_labels  # geerbt aus der Kopfzeile rechts
            confidence = label.score if from_header else label.score * 0.9
            if scan.weak_region:
                confidence *= 0.8  # Teilung nur aus Bezeichnungen untereinander erschlossen
            if label.page > 1 or (not page_has_title and has_current):
                confidence *= 0.7  # Folgeseite ohne passende erste Seite oder Stimme ohne Titel: prüfen
            decision = PageDecision(START, label, "kopf" if from_header else scan.source, round(confidence, 2))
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
        page_number = scan.page_index + 1
        common = dict(raw_text=scan.raw_text, composer=scan.composer, manual=decision.manual,
                      page_label=scan.page_label)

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
            analysis = PageAnalysis(page_number, title, "Besetzungsliste", "", "", confidence=decision.confidence,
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
            name = f"{name} - Seite {scan.page_label}"
        seen[name] += 1
        analysis.copy_number = seen[name]
        if analysis.copy_number > 1:
            name = f"{name} ({analysis.copy_number})"
        analysis.output_name = name

        kind = {"besetzung": "roster", "unbekannt": "unknown"}.get(analysis.source, "part")
        label = decision.label if kind == "part" else None
        current = Part(name, [index], folder, analysis.copy_number, label, kind, scan.page_label)
        current_analysis = analysis
        parts.append(current)
        analyses.append(analysis)
    return analyses, parts


def build_parts(scans: Sequence[PageScan], title: str) -> Tuple[List[PageAnalysis], List[Part]]:
    return assemble_parts(scans, classify_pages(scans, title), title)


# --- Hauptablauf -------------------------------------------------------------


@dataclass
class DocumentResult:
    """Analyse eines Stücks (PDF oder Bilder). Die Entscheidungen je Seite sind vor dem Export änderbar."""

    source: Source
    scans: List[PageScan]
    title: str
    decisions: List[PageDecision]
    composer: str = ""
    content_key: str = ""  # Prüfsumme des Inhalts: findet gespeicherte Korrekturen wieder

    @property
    def path(self) -> Path:
        """PDF-Datei bzw. Ordner der Bilder."""
        return self.source.paths[0].parent if self.source.is_images else self.source.paths[0]

    @property
    def name(self) -> str:
        return self.path.name

    def assemble(self) -> Tuple[List[PageAnalysis], List[Part]]:
        return assemble_parts(self.scans, self.decisions, self.title)


def _cache_settings(use_ocr: bool) -> str:
    from .ocr import configure_ocr

    return f"{HEADER_FRACTION}|{use_ocr}|{configure_ocr().languages}"


def analyze_source(
    source: Source,
    page_limit: int | None = None,
    use_ocr: bool = True,
    progress: Optional[ProgressCallback] = None,
    cache: Optional[OcrCache] = None,
    full_pages: bool = False,
    split_spreads: bool = True,
) -> DocumentResult:
    settings = _cache_settings(use_ocr) + (f"|fotos={source.correct_photos}" if source.is_images else "")
    key = file_key(source.paths, settings) if cache else ""
    store = cache.load(key) if cache else {}
    document = open_document(source)
    try:
        scans = scan_document(document, page_limit, use_ocr, progress, store, full_pages, split_spreads)
    finally:
        with FITZ_LOCK:
            document.close()
    if cache:
        cache.save(key, store)
    label_title = title_read_as_label(scans)
    if label_title:  # Titel mit Instrumentnamen: erst die Bezeichnungen richtigstellen, dann den Titel suchen
        scans = drop_title_labels(scans, label_title)
    title = document_title(scans, fallback=source.name)
    scans = drop_title_labels(scans, title)
    return DocumentResult(source, scans, title, classify_pages(scans, title), document_composer(scans),
                          file_key(source.paths, "inhalt"))


def analyze_pdf(
    pdf_path: str | Path,
    page_limit: int | None = None,
    use_ocr: bool = True,
    progress: Optional[ProgressCallback] = None,
    cache: Optional[OcrCache] = None,
    full_pages: bool = False,
) -> DocumentResult:
    """Eine einzelne Datei (PDF oder Bild) analysieren."""
    return analyze_source(Source.from_path(pdf_path), page_limit, use_ocr, progress, cache, full_pages)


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
