"""Gruppiert OCR-Wörter zu Phrasen und bestimmt daraus Titel, Komponist und Stimme."""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field, replace
from typing import Callable, List, Optional, Tuple

from .instruments import TUNINGS, PartLabel, parse_part_label
from .ocr import OcrWord

# Gattungsbezeichnungen, die oft hinter dem Titel stehen ("Mein Heimatland, Marsch").
GENRES = {
    "marsch", "konzertmarsch", "polka", "walzer", "galopp", "ländler", "landler", "choral",
    "ouvertüre", "ouverture", "medley", "foxtrott", "boarischer", "mazurka", "intrade", "hymne",
    "march", "waltz", "overture", "selections",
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
    running_title: str = ""  # Titel aus der laufenden Kopfzeile ("Der Lindenbaum / 1. Horn in F")
    roster: List[str] = field(default_factory=list)

    @property
    def is_roster(self) -> bool:
        return len(self.roster) >= 5


MAX_HEIGHT_RATIO = 2.0  # größere Unterschiede: andere Schrift, z. B. kleine Stimmbezeichnung neben großem Titel


def _alnum(word: OcrWord) -> int:
    return sum(ch.isalnum() for ch in word.text)


def _neighbors(a: OcrWord, b: OcrWord) -> bool:
    """Gleiche Höhe und kleiner horizontaler Abstand (b beginnt rechts von a.x0; Überlappung zählt mit).

    Wörter mit sehr unterschiedlicher Schriftgröße gehören nicht zusammen ("Oboe" klein neben
    "Der Lindenbaum" groß). Reine Satzzeichen sind davon ausgenommen: Ihre Höhe sagt wenig.
    """
    h = max(a.height, b.height)
    if _alnum(a) and _alnum(b) and h > MAX_HEIGHT_RATIO * min(a.height, b.height):
        return False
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


_CREDIT_LABEL = re.compile(r"(musik|music|komponist|text|worte|words|arr\.?|arrangement|bearb\.?|satz)\s*:?\s*$",
                           re.I)


def _below_credit_label(phrase: Phrase, phrases: List[Phrase]) -> bool:
    """Steht direkt über (oder links neben) der Phrase eine Angabe wie "Musik:"? Dann ist sie ein Name."""
    h = phrase.height
    for other in phrases:
        if other is phrase or not _CREDIT_LABEL.search(other.text):
            continue
        above = 0 <= phrase.y0 - other.y1 < 1.5 * h and other.x0 < phrase.x1 and phrase.x0 < other.x1
        left = abs(other.y0 - phrase.y0) < h and 0 <= phrase.x0 - other.x1 < 3 * h
        if above or left:
            return True
    return False


def split_running_header(text: str) -> Optional[Tuple[str, PartLabel]]:
    """Laufende Kopfzeile "Der Lindenbaum / 1. Horn in F": Titel, Schrägstrich, Stimme.

    Nur wenn links kein Instrument steht – "1. Baß / Es" ist eine Bezeichnung mit Stimmung.
    """
    left, slash, right = text.partition("/")
    if not slash or sum(ch.isalpha() for ch in left) < 4 or parse_part_label(left) is not None:
        return None
    label = parse_part_label(right)
    return (left.strip(" :.,-"), label) if label is not None else None


def running_header_label(text: str) -> Optional[PartLabel]:
    split = split_running_header(text)
    return split[1] if split else None


def analyze_words(words: List[OcrWord], not_label: Optional[Callable[[Phrase], bool]] = None) -> HeaderInfo:
    """``not_label`` schließt Phrasen als Stimmbezeichnung aus (z. B. den Stücktitel "Lassus Trombone");
    als Titel bleiben sie möglich."""
    phrases = group_phrases(words)
    info = HeaderInfo(phrases=phrases)
    info.roster = [p.text for p in phrases if ROSTER_LINE.match(p.text)]
    if info.is_roster:
        return info

    found = []
    running: dict = {}  # id(Phrase) -> Titel aus der laufenden Kopfzeile
    for phrase in phrases:
        split = split_running_header(phrase.text)
        if split:
            running[id(phrase)] = split[0]
        if phrase.text.lstrip().startswith("(") or (not_label and not_label(phrase)):
            continue
        label = split[1] if split else parse_part_label(phrase.text)
        if label is not None and label.score >= 0.75:
            found.append((label, phrase))
    if found:
        # Unter ähnlich sicheren Treffern gewinnt der obere: Die Stimmbezeichnung steht ganz oben,
        # Stichnoten-Hinweise wie "Play Tuba" stehen tiefer zwischen den Notenzeilen.
        best_score = max(label.score for label, _ in found)
        label, phrase = min(
            ((l, p) for l, p in found if l.score >= best_score - 0.15),
            key=lambda item: (item[1].y0, -item[0].score),
        )
        if not label.tuning:
            tuning = _find_neighbor_tuning(phrase, phrases)
            if tuning:
                label = replace(label, tuning=tuning)
        info.label, info.label_phrase = label, phrase

    # Titel aus der laufenden Kopfzeile, auch wenn sie nicht die Stimme liefert (z. B. weil ein Titel mit
    # Instrumentnamen sie gerade als Bezeichnung ausschließt): Bevorzugt die gewählte, sonst die oberste.
    if running:
        chosen = running.get(id(info.label_phrase)) if info.label_phrase is not None else None
        info.running_title = chosen or next(running[id(p)] for p in phrases if id(p) in running)

    candidates = []
    for phrase in phrases:
        if phrase is info.label_phrase or id(phrase) in running or not _is_text_like(phrase):
            continue
        text = phrase.text.strip()
        lowered = text.lower()
        composer = re.match(r"[vy]on:?\s+(.+)", text, flags=re.I)  # OCR liest "von" gern als "yon"
        if composer:
            info.composer = info.composer or composer.group(1).strip()
            continue
        if _below_credit_label(phrase, phrases):  # "Musik:" darüber -> Name, kein Titel
            info.composer = info.composer or text
            continue
        if text.startswith("(") or lowered.startswith(("musik", "text", "arr", "bearb", "satz")):
            continue
        if lowered.strip(" ,.") in GENRES or re.search(r"\d", text):
            continue
        candidates.append(phrase)
    if candidates:
        # Die größte Zeile, bei ähnlicher Größe die oberste: Tempoangaben ("Ruhig") stehen tiefer und haben
        # wegen Unterlängen und Verzierung oft eine ebenso große OCR-Box.
        tallest = max(p.height for p in candidates)
        title_phrase = min((p for p in candidates if p.height >= 0.8 * tallest), key=lambda p: (p.y0, -p.height))
        info.title = strip_genre(title_phrase.text)
    return info
