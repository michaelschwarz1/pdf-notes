"""Mehrere Stimmen auf einer Seite: Raster aus wiederholten Titeln erkennen.

Beispiel "King Size": vier Marschbuch-Stimmen im 2x2-Raster auf einer Querformat-Seite, jede mit
eigenem Titel "KING - SIZE". Jedes Titel-Vorkommen markiert den Anfang einer Stimme.
Alle Koordinaten sind Seitenkoordinaten (Punkt).
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import List, Optional, Sequence

from .instruments import fold, parse_part_label
from .layout import GENRES, Phrase, group_phrases
from .ocr import OcrWord


@dataclass(frozen=True)
class Region:
    name: str  # "links", "oben rechts", …
    x0: float
    y0: float
    x1: float
    y1: float
    weak: bool = False  # nur aus Bezeichnungen untereinander erschlossen: bitte prüfen

    def contains(self, word: OcrWord) -> bool:
        cx = (word.x0 + word.x1) / 2
        return self.x0 <= cx < self.x1 and self.y0 <= word.cy < self.y1


def _title_like(phrases: Sequence[Phrase]) -> List[Phrase]:
    """Große, gut lesbare Textzeilen, die keine Stimmbezeichnung sind."""
    # Titel sind kurz; lange Zeilen sind Liedtext oder Fließtext.
    texts = [p for p in phrases if 4 <= p.letters <= 40 and p.conf >= 60]
    if not texts:
        return []
    tallest = max(p.height for p in texts)
    result = []
    for phrase in texts:
        label = parse_part_label(phrase.text)
        if phrase.height >= 0.75 * tallest and not (label and label.score >= 0.75):
            result.append(phrase)
    return result


def _title_key(text: str) -> str:
    """Titel ohne Gattungswort: "KING March - SIZE" (Untertitel in die Zeile gerutscht) = "KING - SIZE"."""
    return fold(" ".join(word for word in text.split() if word.lower().strip(",.") not in GENRES))


def repeated_titles(phrases: Sequence[Phrase], height: Optional[float] = None) -> List[Phrase]:
    """Die größte Gruppe gleichlautender Titelzeilen (mindestens zwei), sonst leer.

    Mit ``height`` (Seitenhöhe) muss das erste Vorkommen oben stehen: Die erste Stimme einer Seite beginnt
    oben, wiederholte Anweisungen ("Fine") oder Liedzeilen stehen dagegen mitten in den Noten.
    """
    candidates = _title_like(phrases)
    best: List[Phrase] = []
    for phrase in candidates:
        key = _title_key(phrase.text)
        group = [p for p in candidates if SequenceMatcher(None, key, _title_key(p.text)).ratio() >= 0.8]
        if len(group) > len(best):
            best = group
    if len(best) < 2 or (height is not None and min(p.y0 for p in best) > 0.2 * height):
        return []
    return best


def _cluster(values: List[float], min_gap: float) -> List[List[float]]:
    clusters: List[List[float]] = []
    for value in sorted(values):
        if clusters and value - clusters[-1][-1] < min_gap:
            clusters[-1].append(value)
        else:
            clusters.append([value])
    return clusters


def _names(rows: int, cols: int) -> List[List[str]]:
    vertical = {1: [""], 2: ["oben", "unten"], 3: ["oben", "Mitte", "unten"]}.get(rows)
    horizontal = {1: [""], 2: ["links", "rechts"], 3: ["links", "Mitte", "rechts"]}.get(cols)
    if vertical is None or horizontal is None:
        return [[f"Teil {r * cols + c + 1}" for c in range(cols)] for r in range(rows)]
    return [[f"{v} {h}".strip() for h in horizontal] for v in vertical]


ANCHOR_MIN_CONF = 70  # Notenrauschen ("aT asses" ~ "Basses") hat deutlich geringere OCR-Sicherheit


def _anchor_labels(phrases: Sequence[Phrase]) -> List[Phrase]:
    """Gut lesbare Stimmbezeichnungen, die als Anker für eine Seitenteilung taugen."""
    result = []
    for phrase in phrases:
        if phrase.conf < ANCHOR_MIN_CONF:
            continue
        label = parse_part_label(phrase.text)
        if label and label.score >= 0.75:
            result.append(phrase)
    return result


def side_by_side_labels(phrases: Sequence[Phrase], width: float) -> List[Phrase]:
    """Stimmbezeichnungen in verschiedenen Spalten auf gleicher Höhe ("1st Bb Clarinet" links,
    "3rd Bb Clarinet" rechts). Die gleiche Höhe schließt Angaben im Notentext aus ("Solo Becken")."""
    labels = _anchor_labels(phrases)
    for anchor in labels:
        same_row = [p for p in labels if abs(p.y0 - anchor.y0) <= 2 * max(p.height, anchor.height)]
        if len(_cluster([(p.x0 + p.x1) / 2 for p in same_row], width * 0.3)) >= 2 and _distinct(same_row):
            return labels
    return []


def _distinct(phrases: Sequence[Phrase]) -> bool:
    """Mindestens zwei verschiedene Stimmen. Zweimal dieselbe laufende Kopfzeile nebeneinander
    ("Der Lindenbaum / Keyboard") ist eine Stimme über eine Doppelseite, kein Mehrfach-Druck."""
    keys = set()
    for phrase in phrases:
        label = parse_part_label(phrase.text)
        keys.add((label.instrument, label.voice, label.tuning) if label else phrase.text)
    return len(keys) >= 2


def is_multi_part_header(phrases: Sequence[Phrase], width: float) -> bool:
    """Deutet der Kopfbereich auf mehrere Stimmen nebeneinander hin?"""
    return bool(repeated_titles(phrases) or side_by_side_labels(phrases, width))


def _column_fit(titles: Sequence[Phrase], labels: Sequence[Phrase], width: float, count: int) -> float:
    """Anteil der Anker, die zu ``count`` gleich breiten Spalten passen (0, wenn eine Spalte leer bleibt).

    Modell eines Mehrfach-Drucks: Titel stehen mittig in ihrer Spalte, Stimmbezeichnungen am linken Rand.
    """
    column_width = width / count
    fitting, used = 0, set()
    for phrase in titles:
        center = (phrase.x0 + phrase.x1) / 2
        column = min(count - 1, int(center // column_width))
        if abs(center - (column + 0.5) * column_width) <= 0.2 * column_width:
            fitting += 1
            used.add(column)
    for phrase in labels:
        column = min(count - 1, int(phrase.x0 // column_width))
        if phrase.x0 - column * column_width <= 0.3 * column_width:
            fitting += 1
            used.add(column)
    total = len(titles) + len(labels)
    return fitting / total if total and len(used) == count else 0.0


def _column_count(titles: Sequence[Phrase], labels: Sequence[Phrase], width: float) -> int:
    """Spaltenzahl mit der besten Übereinstimmung; einzelne Störwörter fallen kaum ins Gewicht."""
    best_count, best_fit = 1, 0.0
    for count in (2, 3):
        fit = _column_fit(titles, labels, width, count)
        if fit >= 0.6 and fit > best_fit + 0.05:  # bei Gleichstand gewinnt die kleinere Zahl
            best_count, best_fit = count, fit
    return best_count


def stacked_labels(phrases: Sequence[Phrase], width: float, height: float) -> List[Phrase]:
    """Stimmbezeichnungen am linken Rand in deutlich verschiedener Höhe (zwei Stimmen untereinander).

    Nur die jeweils erste Bezeichnung einer Höhe zählt; Treffer mitten in der Zeile (Stichnoten wie
    "Play Tuba") liegen nicht am linken Rand.
    """
    # Im unteren Fünftel beginnt keine eigene Stimme mehr ("Bells" als Instrumentenwechsel am Seitenende).
    labels = [p for p in _anchor_labels(phrases) if p.x0 < 0.3 * width and p.y0 < 0.8 * height]
    rows = _cluster([p.y0 for p in labels], height * 0.2)
    if len(rows) < 2:
        return []
    return [min((p for p in labels if p.y0 in row), key=lambda p: p.x0) for row in rows]


def find_regions(words: Sequence[OcrWord], width: float, height: float,
                 allow_stacked: bool = False) -> List[Region]:
    """Teilt die Seite in ein Raster aus Stimmen; eine leere Liste heißt: nur eine Stimme.

    Anker sind wiederholte Titel und Stimmbezeichnungen. Aus ihnen ergeben sich Zahl der Spalten und
    die Oberkanten der Zeilen. Es werden immer alle Felder des Rasters zurückgegeben – auch eines ohne
    lesbaren Anker, damit beim Export kein Teil der Seite verloren geht.
    """
    phrases = group_phrases(list(words))
    titles = repeated_titles(phrases, height)
    labels = side_by_side_labels(phrases, width)
    anchors = titles + labels
    weak = False
    if len(anchors) < 2 and allow_stacked:
        anchors = labels = stacked_labels(phrases, width, height)
        weak = True
    if len(anchors) < 2:
        return []
    column_count = _column_count(titles, labels, width)
    rows = _cluster([p.y0 for p in anchors], height * 0.2)
    if column_count * len(rows) < 2:
        return []

    # Gleich breite Spalten: Mehrfach-Drucke (2 oder 4 Stimmen pro Bogen) teilen die Seite gleichmäßig;
    # Stimmbezeichnungen stehen am Spaltenrand und taugen nicht als Mittelpunkt.
    x_edges = [width * c / column_count for c in range(column_count + 1)]
    anchor_height = max(p.height for p in anchors)
    # Eine Stimme beginnt knapp über ihrem obersten Anker; mehr Abstand würde die Fußzeile
    # (z. B. Copyright) der darüberliegenden Stimme mit abschneiden.
    row_tops = [max(0.0, min(r) - 0.6 * anchor_height) for r in rows]
    y_edges = [0.0] + row_tops[1:] + [height]

    names = _names(len(rows), column_count)
    return [
        Region(names[r][c], x_edges[c], y_edges[r], x_edges[c + 1], y_edges[r + 1], weak)
        for r in range(len(rows))
        for c in range(column_count)
    ]
