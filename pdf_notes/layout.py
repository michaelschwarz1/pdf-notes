"""Gruppiert OCR-Wörter zu Phrasen und bestimmt daraus Titel, Komponist und Stimme."""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field
from typing import List, Optional

from .instruments import TUNINGS, PartLabel, parse_part_label
from .ocr import OcrWord

# Gattungsbezeichnungen, die oft hinter dem Titel stehen ("Mein Heimatland, Marsch").
GENRES = {
    "marsch", "konzertmarsch", "polka", "walzer", "galopp", "ländler", "landler", "choral",
    "ouvertüre", "ouverture", "medley", "foxtrott", "boarischer", "mazurka", "intrade", "hymne",
}
ROSTER_LINE = re.compile(r"^\s*\d{1,2}\s*[xX×]\s+\S")


@dataclass
class Phrase:
    words: List[OcrWord]

    @property
    def text(self) -> str:
        return " ".join(w.text for w in self.words)

    @property
    def x0(self) -> float:
        return min(w.x0 for w in self.words)

    @property
    def x1(self) -> float:
        return max(w.x1 for w in self.words)

    @property
    def y0(self) -> float:
        return min(w.y0 for w in self.words)

    @property
    def y1(self) -> float:
        return max(w.y1 for w in self.words)

    @property
    def height(self) -> float:
        return statistics.median(w.height for w in self.words)

    @property
    def conf(self) -> float:
        return statistics.mean(w.conf for w in self.words)

    @property
    def letters(self) -> int:
        return sum(ch.isalpha() for ch in self.text)


@dataclass
class HeaderInfo:
    phrases: List[Phrase]
    label: Optional[PartLabel] = None
    label_phrase: Optional[Phrase] = None
    title: str = ""
    composer: str = ""
    roster: List[str] = field(default_factory=list)

    @property
    def is_roster(self) -> bool:
        return len(self.roster) >= 5


def _neighbors(a: OcrWord, b: OcrWord) -> bool:
    """Gleiche Höhe und kleiner horizontaler Abstand (b beginnt rechts von a.x0; Überlappung zählt mit)."""
    h = max(a.height, b.height)
    return abs(a.cy - b.cy) < 0.5 * h and b.x0 - a.x1 < 2.0 * h


def group_phrases(words: List[OcrWord]) -> List[Phrase]:
    """Verbindet benachbarte Wörter zu Phrasen.

    So werden "Klarinette in Bb 1", "Abendrot" und "von Milo Srajber", die auf
    gleicher Höhe stehen, zu drei getrennten Phrasen.
    """
    ordered = sorted(words, key=lambda w: w.x0)
    parent = list(range(len(ordered)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    max_gap = 2.0 * max((w.height for w in ordered), default=0)
    for i, a in enumerate(ordered):
        for j in range(i + 1, len(ordered)):
            b = ordered[j]
            if b.x0 - a.x1 >= max_gap:
                break  # sortiert nach x0: alle weiteren Wörter liegen noch weiter rechts
            if _neighbors(a, b):
                parent[root(j)] = root(i)

    groups: dict = {}
    for i, word in enumerate(ordered):
        groups.setdefault(root(i), []).append(word)
    phrases = [Phrase(sorted(g, key=lambda w: w.x0)) for g in groups.values()]
    phrases.sort(key=lambda p: (p.y0, p.x0))
    return phrases


def strip_genre(title: str) -> str:
    parts = [part.strip() for part in title.split(",")]
    if len(parts) > 1 and parts[-1].lower() in GENRES:
        parts = parts[:-1]
    return ", ".join(parts).strip(" ,.")


def _is_text_like(phrase: Phrase) -> bool:
    return phrase.letters >= 4 and phrase.conf >= 70 and phrase.letters >= 0.7 * len(phrase.text.replace(" ", ""))


def _find_neighbor_tuning(label_phrase: Phrase, phrases: List[Phrase]) -> str:
    """Stimmung in einer eigenen Phrase direkt neben/unter der Bezeichnung ("Piccolo" + "C")."""
    h = label_phrase.height
    for other in phrases:
        if other is label_phrase:
            continue
        match = re.fullmatch(r"/?\s*(\w{1,2})", other.text.strip())
        if not match or match.group(1) not in TUNINGS:
            continue
        same_line = abs(other.y0 - label_phrase.y0) < h and 0 <= other.x0 - label_phrase.x1 < 4 * h
        below = 0 <= other.y0 - label_phrase.y1 < 1.5 * h and abs(other.x0 - label_phrase.x0) < 3 * h
        if same_line or below:
            return TUNINGS[match.group(1)]
    return ""


def analyze_words(words: List[OcrWord]) -> HeaderInfo:
    phrases = group_phrases(words)
    info = HeaderInfo(phrases=phrases)
    info.roster = [p.text for p in phrases if ROSTER_LINE.match(p.text)]
    if info.is_roster:
        return info

    best: Optional[tuple] = None
    for phrase in phrases:
        if phrase.text.lstrip().startswith("("):
            continue
        label = parse_part_label(phrase.text)
        if label is None or label.score < 0.75:
            continue
        # Bei Gleichstand gewinnt die höher stehende Phrase.
        rank = (label.score, -phrase.y0)
        if best is None or rank > best[0]:
            best = (rank, label, phrase)
    if best is not None:
        _, label, phrase = best
        if not label.tuning:
            tuning = _find_neighbor_tuning(phrase, phrases)
            if tuning:
                label = PartLabel(label.instrument, label.voice, tuning, label.score, label.text)
        info.label, info.label_phrase = label, phrase

    candidates = []
    for phrase in phrases:
        if phrase is info.label_phrase or not _is_text_like(phrase):
            continue
        text = phrase.text.strip()
        lowered = text.lower()
        composer = re.match(r"[vy]on:?\s+(.+)", text, flags=re.I)  # OCR liest "von" gern als "yon"
        if composer:
            info.composer = info.composer or composer.group(1).strip()
            continue
        if text.startswith("(") or lowered.startswith(("musik", "text", "arr", "bearb", "satz")):
            continue
        if lowered.strip(" ,.") in GENRES or re.search(r"\d", text):
            continue
        candidates.append(phrase)
    if candidates:
        title_phrase = max(candidates, key=lambda p: (p.height, -p.y0))
        info.title = strip_genre(title_phrase.text)
    return info
