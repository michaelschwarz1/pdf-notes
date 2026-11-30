"""Instrumentenkatalog und Parser für Stimmbezeichnungen wie "2. Klarinette / B"."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Sequence, Tuple

# Kanonischer Name -> Schreibweisen (inkl. Abkürzungen). Abgleich erfolgt "gefaltet":
# klein, ohne Umlaute, ohne Leerzeichen/Bindestriche ("Alt-Sax." -> "altsax").
CATALOG: Dict[str, Sequence[str]] = {
    "Piccolo": ["Piccolo", "Pikkolo"],
    "Flöte": ["Flöte", "Floete", "Querflöte", "Flute", "Flutes"],
    "Oboe": ["Oboe", "Oboes"],
    "Englischhorn": ["Englischhorn", "English Horn"],
    "Fagott": ["Fagott", "Bassoon", "Bassoons"],
    "Klarinette": ["Klarinette", "Clarinet", "Clarinets", "Klar"],
    "Altklarinette": ["Altklarinette", "Alto Clarinet"],
    "Bassklarinette": ["Bassklarinette", "Bass-Klar", "Bass Clarinet"],
    "Saxophon": ["Saxophon", "Saxofon", "Saxophone"],
    "Sopransaxophon": ["Sopransaxophon", "Sopransaxofon", "Sopran-Sax", "Soprano Saxophone", "Soprano Sax"],
    "Altsaxophon": ["Altsaxophon", "Altsaxofon", "Alt-Sax", "Alto Saxophone", "Alto Sax"],
    "Tenorsaxophon": ["Tenorsaxophon", "Tenorsaxofon", "Tenor-Sax", "Tenor Saxophone", "Tenor Sax"],
    "Baritonsaxophon": ["Baritonsaxophon", "Barytonsaxophon", "Baritonsaxofon", "Bariton-Sax", "Baryton-Sax",
                        "Baritone Saxophone", "Baritone Sax"],
    "Flügelhorn": ["Flügelhorn", "Fluegelhorn", "Flgh", "Flghn"],
    "Bassflügelhorn": ["Bassflügelhorn"],
    "Trompete": ["Trompete", "Trumpet", "Trumpets"],
    "Basstrompete": ["Basstrompete"],
    "Kornett": ["Kornett", "Cornet", "Cornets"],
    "Piston": ["Piston"],
    "Horn": ["Horn", "Horns", "Waldhorn", "French Horn"],
    "Tenorhorn": ["Tenorhorn"],
    "Bariton": ["Bariton", "Baryton", "Baritone"],
    "Euphonium": ["Euphonium"],
    "Posaune": ["Posaune", "Trombone", "Trombones"],
    "Bassposaune": ["Bassposaune", "Bass Trombone"],
    "Tuba": ["Tuba"],
    "Bass": ["Bass", "Baß", "Basses"],
    "Kontrabass": ["Kontrabass", "String Bass", "Double Bass"],
    "E-Bass": ["E-Bass", "Electric Bass"],
    "Schlagzeug": ["Schlagzeug", "Drums", "Percussion", "Drum Set"],
    "Kleine Trommel": ["Kleine Trommel", "Snare Drum", "Side Drum"],
    "Große Trommel": ["Große Trommel", "Bass Drum"],
    "Pauken": ["Pauken", "Pauke", "Timpani"],
    "Becken": ["Becken", "Cymbals"],
    "Glockenspiel": ["Glockenspiel", "Bells"],
    "Lyra": ["Lyra"],
    "Xylophon": ["Xylophon"],
    "Mallets": ["Mallets", "Mallet Percussion"],
    "Singstimme": ["Singstimme", "Gesang", "Vocal"],
    "Partitur": ["Partitur", "Full Score", "Score"],
    "Direktion": ["Direktion", "Conductor"],
    "Violine": ["Violine"],
    "Viola": ["Viola"],
    "Cello": ["Cello", "Violoncello"],
    "Harfe": ["Harfe"],
    "Gitarre": ["Gitarre"],
    "Klavier": ["Klavier", "Piano", "Keyboard"],
    "Akkordeon": ["Akkordeon"],
}

# Stimmungen, normalisiert auf die deutsche Schreibweise.
TUNINGS = {"B": "B", "Bb": "B", "Es": "Es", "Eb": "Es", "F": "F", "C": "C", "As": "As", "Ab": "As", "D": "D", "G": "G"}
_TUNING_RE = "|".join(sorted(TUNINGS, key=len, reverse=True))

# Wörter, die in einer Stimmbezeichnung vorkommen dürfen, ohne dass sie "fremd" wirken.
_LABEL_FILLER = {"in", "u", "und", "and", "stimme", "voice", "part", "st", "nd", "rd", "th"}

_WORD_RE = re.compile(r"[A-Za-zÄÖÜäöüß]+")
_JOINABLE_GAP = re.compile(r"[\s\-.]*")


def fold(value: str) -> str:
    value = value.lower().replace("ß", "ss").replace("ä", "a").replace("ö", "o").replace("ü", "u")
    return re.sub(r"[^a-z0-9]", "", value)


ALIASES: List[Tuple[str, str]] = [(fold(alias), canon) for canon, aliases in CATALOG.items() for alias in aliases]


def add_alias(name: str, canonical: Optional[str] = None) -> None:
    """Ergänzt eine Schreibweise; leert den Ergebnisspeicher der Suche."""
    alias = fold(name)
    if alias and alias not in {a for a, _ in ALIASES}:
        ALIASES.append((alias, canonical or name.strip()))
        find_instrument.cache_clear()


# Eigene Bezeichnungen (Einstellung "Instrumente umbenennen"): erkanntes Instrument -> gewünschter Name,
# z. B. {"Kornett": "Flügelhorn", "Bass": "Tuba"}. Gilt für jede erkannte Stimme und damit für Prüfansicht,
# Dateinamen, Ordner, Metadaten und Besetzung.
RENAMES: Dict[str, str] = {}


def set_renames(mapping: Dict[str, str]) -> None:
    RENAMES.clear()
    RENAMES.update({k.strip(): v.strip() for k, v in mapping.items() if k.strip() and v.strip() and k.strip() != v.strip()})


def renamed(instrument: str) -> str:
    """Instrumentname nach den eigenen Bezeichnungen (einstufig: "A -> B" und "B -> C" macht A nicht zu C)."""
    return RENAMES.get(instrument, instrument)


def instrument_names() -> List[str]:
    """Alle kanonischen Instrumentnamen (für Auswahllisten)."""
    return sorted({canon for _, canon in ALIASES}, key=str.lower)


@dataclass(frozen=True)
class PartLabel:
    instrument: str
    voice: str = ""
    tuning: str = ""
    score: float = 1.0
    text: str = ""
    clef: str = ""  # nur gesetzt, wenn ausdrücklich angegeben ("Treble Clef", "T.C.")
    solo: bool = False
    page: int = 0  # Seitenangabe am Ende ("Tuba - 2"); 0 = keine

    @property
    def display_instrument(self) -> str:
        name = f"Solo-{self.instrument}" if self.solo else self.instrument
        if self.tuning:
            name += f" in {self.tuning}"
        if self.clef:
            name += f" ({self.clef})"
        return name

    @property
    def key(self) -> Tuple[str, str, str]:
        return (self.instrument, self.tuning, self.voice)

    def matches(self, previous: "PartLabel") -> bool:
        """Bezeichnet diese Angabe dieselbe Stimme wie ``previous``?

        Folgeseiten lassen Stimmung und Ordinalzahl oft weg, daher zählen nur Angaben,
        die auf beiden Seiten vorhanden sind.
        """
        def same(a: str, b: str) -> bool:
            return not a or not b or a == b

        return (
            self.instrument == previous.instrument
            and self.clef == previous.clef
            and self.solo == previous.solo
            and same(self.tuning, previous.tuning)
            and same(self.voice, previous.voice)
        )

    def continues(self, previous: "PartLabel") -> bool:
        """Folgeseite mit Seitenangabe ("3rd Clarinet - 2") zur vorherigen Stimme?"""
        return self.page > 1 and self.matches(previous)


def _similarity(candidate: str, alias: str) -> float:
    if candidate == alias:
        return 1.0
    # Kurze Namen (Horn, Tuba, Bass) nur exakt: sonst trifft fast jedes OCR-Fragment.
    if len(alias) <= 4:
        return 0.0
    threshold = 0.9 if len(alias) <= 6 else 0.8
    # Obergrenze allein aus den Längen: spart den teuren Vergleich für die allermeisten Paare.
    if 2 * min(len(candidate), len(alias)) / (len(candidate) + len(alias)) < threshold:
        return 0.0
    ratio = SequenceMatcher(None, candidate, alias).ratio()
    return ratio if ratio >= threshold else 0.0


@lru_cache(maxsize=8192)  # gleiche Textfragmente wiederholen sich auf vielen Seiten
def find_instrument(text: str) -> Optional[Tuple[str, float, int, int]]:
    """Sucht das am besten passende Instrument in einem Text.

    Prüft Fenster aus 1-3 benachbarten Wörtern, damit getrennte Schreibweisen
    ("Alt-Sax.", "T rompete") ebenso passen. Liefert (Name, Score, Start, Ende).

    Bei gleich gutem Treffer gewinnt das zuerst genannte Instrument ("Flute & C Piccolo" ist die
    Flötenstimme mit Wechsel auf Piccolo), bei gleichem Anfang der längere Name ("Bass Clarinet").
    """
    tokens = list(_WORD_RE.finditer(text))
    best: Optional[Tuple[float, int, str, int, int]] = None  # (Score, Länge, Name, Start, Ende)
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
                start = window[0].start()
                if score and (best is None or (score, -start, len(alias)) > (best[0], -best[3], best[1])):
                    best = (score, len(alias), canon, window[0].start(), window[-1].end())
    if best is None:
        return None
    return best[2], best[0], best[3], best[4]


# Notenschlüssel-Angaben unterscheiden eigene Stimmen (Bariton im Violinschlüssel).
_CLEFS = [
    (re.compile(r"treble\s*clef|\bT\.\s*C(?![A-Za-z])\.?|violinschl\w*", re.I), "Violinschlüssel"),
    (re.compile(r"bass\s*clef|\bB\.\s*C(?![A-Za-z])\.?|bassschl\w*", re.I), "Bassschlüssel"),
]
# Gedruckte Schlüssel-Symbole hinter dem Namen ("1st BARITONE 𝄢") liest die OCR als Zeichen:
# 𝄞 als "6", "&" oder "§", 𝄢 als "9:", "?:" oder nur "9". Nur am Ende der Bezeichnung ausgewertet.
_TREBLE_GLYPH = re.compile(r"^\s*(?:6|&|§)\s*[|\]]*\s*$")
_BASS_GLYPH = re.compile(r"^\s*(?:9\s*:?|\?:)\s*[|\]]*\s*$")
# Eine einzelne "9" (ohne Doppelpunkt) ist nur bei Instrumenten mit Bassschlüssel-Ausgabe ein 𝄢;
# sonst ist sie meist eine falsch gelesene "3".
_BASS_CLEF_INSTRUMENTS = {
    "Bariton", "Euphonium", "Posaune", "Bassposaune", "Tuba", "Bass", "Kontrabass", "Fagott", "Tenorhorn",
}


_ROMAN = {"I": "1", "II": "2", "III": "3", "IV": "4", "V": "5", "VI": "6", "VII": "7", "VIII": "8"}
# Nur alleinstehende Großbuchstaben-Gruppen: "Trumpet III", "II. Posaune", "Trompete I/II".
_ROMAN_RE = re.compile(r"(?<![A-Za-z])(VIII|VII|VI|IV|V|III|II|I)(?![A-Za-z])")


def _normalize(text: str) -> str:
    text = re.sub(r"\([^)]*\)?", " ", text)  # "(Bassflügelhorn /B)" ist nur ein Zusatz
    text = re.sub(r"\b[Iil](st)\b", r"1\1", text)  # OCR liest "1st" oft als "Ist" oder "ist"
    text = re.sub(r"\b([A-G])[>♭»’](?![A-Za-z0-9])", r"\1b", text)  # "E♭" bzw. OCR "E>", "B»", "B’" -> "Eb"/"Bb"
    return _ROMAN_RE.sub(lambda m: _ROMAN[m.group(1)], text)  # römische Stimmnummern -> Ziffern


def foreign_words(text: str) -> List[str]:
    """Wörter neben dem Instrumentnamen, die in keine Stimmbezeichnung gehören ("Lassus" in "Lassus
    Trombone"). Leer, wenn kein Instrument vorkommt oder der Text eine reine Bezeichnung ist."""
    cleaned = _normalize(text)
    found = find_instrument(cleaned)
    if found is None:
        return []
    rest = cleaned[: found[2]] + " " + cleaned[found[3] :]
    return [w for w in _WORD_RE.findall(rest)
            if len(w) >= 3 and w.lower() not in _LABEL_FILLER and w not in TUNINGS and w.lower() != "solo"]


def parse_part_label(text: str) -> Optional[PartLabel]:
    """Zerlegt eine Kopfzeile wie "Klarinette in Bb 2", "1.Baß / Es" oder "1st Eb ALTO SAXOPHONE"."""
    cleaned = _normalize(text)

    page = 0
    page_match = re.search(r"\s[-–]\s*(\d{1,2})\s*$", cleaned)  # "3rd Clarinet - 2" = Seite 2
    if page_match:
        page = int(page_match.group(1))
        cleaned = cleaned[: page_match.start()]

    clef = ""
    for pattern, name in _CLEFS:  # vor der Instrumentsuche entfernen: "Bass Clef" ist kein Bass
        if pattern.search(cleaned):
            clef = name
            cleaned = pattern.sub(" ", cleaned)
            break

    cleaned = re.sub(r"\bsolo(?=[A-Za-zÄÖÜäöü])", "Solo ", cleaned, flags=re.I)  # "Soloflügelhorn"
    solo = bool(re.search(r"\bsolo\b", cleaned, re.I))
    cleaned = re.sub(r"\bsolo\b", " ", cleaned, flags=re.I)

    found = find_instrument(cleaned)
    if found is None:
        return None
    instrument, score, start, end = found
    before, after = cleaned[:start], cleaned[end:]

    tuning = ""
    prefix = re.search(rf"(?<![A-Za-z])({_TUNING_RE})\s*-?\s*$", before)  # "Bb-Trompete", "Eb ALTO SAX"
    if prefix:
        tuning = TUNINGS[prefix.group(1)]
        before = before[: prefix.start()]
    else:
        # "in Bb", "/ B", "/F" – auch mit Stimmnummer dazwischen: "Trumpet 2 in Bb"
        suffix = re.match(rf"\.?\s*(\d\.?)?\s*(?:in\b|/|-)?\s*({_TUNING_RE})(?![A-Za-z])", after)  # "Flgh. / B"
        if suffix:
            tuning = TUNINGS[suffix.group(2)]
            after = " " + (suffix.group(1) or "") + after[suffix.end() :]

    if not clef:
        if _TREBLE_GLYPH.match(after):
            clef, after = "Violinschlüssel", ""
        elif _BASS_GLYPH.match(after) and (":" in after or instrument in _BASS_CLEF_INSTRUMENTS):
            clef, after = "Bassschlüssel", ""

    voices: List[str] = []
    # Stimmen 1-8; eine "9" ist in Blasorchester-Stimmen praktisch immer ein OCR-Fehler.
    for digit in re.findall(r"(?<!\d)([1-8])(?!\d)", before + " " + after[:12]):
        if digit not in voices:
            voices.append(digit)

    # Fremdwörter im selben Textblock senken das Vertrauen (z. B. ein Titel "Der Trompeter").
    leftovers = [
        w for w in _WORD_RE.findall(before + " " + after)
        if len(w) >= 3 and w.lower() not in _LABEL_FILLER
    ]
    score = max(0.0, score - 0.1 * len(leftovers))

    return PartLabel(renamed(instrument), "+".join(voices), tuning, round(score, 2), text.strip(), clef, solo, page)
