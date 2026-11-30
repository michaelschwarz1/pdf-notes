"""Instrumentenkatalog und Parser für Stimmbezeichnungen wie "2. Klarinette / B"."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Sequence, Tuple

# Kanonischer Name -> Schreibweisen (inkl. Abkürzungen). Abgleich erfolgt "gefaltet":
# klein, ohne Umlaute, ohne Leerzeichen/Bindestriche ("Alt-Sax." -> "altsax").
CATALOG: Dict[str, Sequence[str]] = {
    "Piccolo": ["Piccolo", "Pikkolo"],
    "Flöte": ["Flöte", "Floete", "Querflöte", "Flute"],
    "Oboe": ["Oboe"],
    "Englischhorn": ["Englischhorn"],
    "Fagott": ["Fagott", "Bassoon"],
    "Klarinette": ["Klarinette", "Clarinet", "Klar"],
    "Bassklarinette": ["Bassklarinette", "Bass-Klar"],
    "Saxophon": ["Saxophon", "Saxofon"],
    "Sopransaxophon": ["Sopransaxophon", "Sopransaxofon", "Sopran-Sax"],
    "Altsaxophon": ["Altsaxophon", "Altsaxofon", "Alt-Sax"],
    "Tenorsaxophon": ["Tenorsaxophon", "Tenorsaxofon", "Tenor-Sax"],
    "Baritonsaxophon": ["Baritonsaxophon", "Barytonsaxophon", "Baritonsaxofon", "Bariton-Sax", "Baryton-Sax"],
    "Flügelhorn": ["Flügelhorn", "Fluegelhorn"],
    "Bassflügelhorn": ["Bassflügelhorn"],
    "Trompete": ["Trompete", "Trumpet"],
    "Basstrompete": ["Basstrompete"],
    "Kornett": ["Kornett", "Cornet"],
    "Piston": ["Piston"],
    "Horn": ["Horn", "Waldhorn"],
    "Tenorhorn": ["Tenorhorn"],
    "Bariton": ["Bariton", "Baryton"],
    "Euphonium": ["Euphonium"],
    "Posaune": ["Posaune", "Trombone"],
    "Bassposaune": ["Bassposaune"],
    "Tuba": ["Tuba"],
    "Bass": ["Bass", "Baß"],
    "Kontrabass": ["Kontrabass"],
    "E-Bass": ["E-Bass"],
    "Schlagzeug": ["Schlagzeug", "Drums"],
    "Kleine Trommel": ["Kleine Trommel"],
    "Große Trommel": ["Große Trommel"],
    "Pauken": ["Pauken", "Pauke"],
    "Becken": ["Becken"],
    "Glockenspiel": ["Glockenspiel"],
    "Lyra": ["Lyra"],
    "Xylophon": ["Xylophon"],
    "Mallets": ["Mallets"],
    "Singstimme": ["Singstimme", "Gesang"],
    "Partitur": ["Partitur"],
    "Direktion": ["Direktion"],
    "Violine": ["Violine"],
    "Viola": ["Viola"],
    "Cello": ["Cello", "Violoncello"],
    "Harfe": ["Harfe"],
    "Gitarre": ["Gitarre"],
    "Klavier": ["Klavier", "Piano"],
    "Akkordeon": ["Akkordeon"],
}

# Stimmungen, normalisiert auf die deutsche Schreibweise.
TUNINGS = {"B": "B", "Bb": "B", "Es": "Es", "Eb": "Es", "F": "F", "C": "C", "As": "As", "Ab": "As", "D": "D", "G": "G"}
_TUNING_RE = "|".join(sorted(TUNINGS, key=len, reverse=True))

# Wörter, die in einer Stimmbezeichnung vorkommen dürfen, ohne dass sie "fremd" wirken.
_LABEL_FILLER = {"in", "u", "und", "stimme", "voice", "part"}

_WORD_RE = re.compile(r"[A-Za-zÄÖÜäöüß]+")
_JOINABLE_GAP = re.compile(r"[\s\-.]*")


def fold(value: str) -> str:
    value = value.lower().replace("ß", "ss").replace("ä", "a").replace("ö", "o").replace("ü", "u")
    return re.sub(r"[^a-z0-9]", "", value)


ALIASES: List[Tuple[str, str]] = [(fold(alias), canon) for canon, aliases in CATALOG.items() for alias in aliases]


@dataclass(frozen=True)
class PartLabel:
    instrument: str
    voice: str = ""
    tuning: str = ""
    score: float = 1.0
    text: str = ""

    @property
    def display_instrument(self) -> str:
        return f"{self.instrument} in {self.tuning}" if self.tuning else self.instrument

    @property
    def key(self) -> Tuple[str, str, str]:
        return (self.instrument, self.tuning, self.voice)


def _similarity(candidate: str, alias: str) -> float:
    if candidate == alias:
        return 1.0
    # Kurze Namen (Horn, Tuba, Bass) nur exakt: sonst trifft fast jedes OCR-Fragment.
    if len(alias) <= 4:
        return 0.0
    ratio = SequenceMatcher(None, candidate, alias).ratio()
    threshold = 0.9 if len(alias) <= 6 else 0.8
    return ratio if ratio >= threshold else 0.0


def find_instrument(text: str) -> Optional[Tuple[str, float, int, int]]:
    """Sucht das am besten passende Instrument in einem Text.

    Prüft Fenster aus 1-3 benachbarten Wörtern, damit getrennte Schreibweisen
    ("Alt-Sax.", "T rompete") ebenso passen. Liefert (Name, Score, Start, Ende).
    """
    tokens = list(_WORD_RE.finditer(text))
    best: Optional[Tuple[float, int, str, int, int]] = None
    for i in range(len(tokens)):
        for n in (1, 2, 3):
            window = tokens[i : i + n]
            if len(window) < n:
                break
            if n > 1 and not _JOINABLE_GAP.fullmatch(text[window[-2].end() : window[-1].start()]):
                break
            joined = fold("".join(t.group() for t in window))
            for alias, canon in ALIASES:
                score = _similarity(joined, alias)
                if score and (best is None or (score, len(alias)) > (best[0], best[1])):
                    best = (score, len(alias), canon, window[0].start(), window[-1].end())
    if best is None:
        return None
    return best[2], best[0], best[3], best[4]


def parse_part_label(text: str) -> Optional[PartLabel]:
    """Zerlegt eine Kopfzeile wie "Klarinette in Bb 2" oder "1.Baß / Es"."""
    cleaned = re.sub(r"\([^)]*\)?", " ", text)  # "(Bassflügelhorn /B)" ist nur ein Zusatz
    found = find_instrument(cleaned)
    if found is None:
        return None
    instrument, score, start, end = found
    before, after = cleaned[:start], cleaned[end:]

    tuning = ""
    prefix = re.search(rf"(?<![A-Za-z])({_TUNING_RE})\s*-\s*$", before)  # "Bb-Trompete"
    if prefix:
        tuning = TUNINGS[prefix.group(1)]
        before = before[: prefix.start()]
    else:
        suffix = re.match(rf"\s*(?:in\b|/|-)?\s*({_TUNING_RE})(?![A-Za-z])", after)  # "in Bb", "/ B", "/F"
        if suffix:
            tuning = TUNINGS[suffix.group(1)]
            after = after[suffix.end() :]

    voices: List[str] = []
    for digit in re.findall(r"(?<!\d)([1-9])(?!\d)", before + " " + after[:12]):
        if digit not in voices:
            voices.append(digit)

    # Fremdwörter im selben Textblock senken das Vertrauen (z. B. ein Titel "Der Trompeter").
    leftovers = [
        w for w in _WORD_RE.findall(before + " " + after)
        if len(w) >= 3 and w.lower() not in _LABEL_FILLER
    ]
    score = max(0.0, score - 0.1 * len(leftovers))

    return PartLabel(instrument, "+".join(voices), tuning, round(score, 2), text.strip())
