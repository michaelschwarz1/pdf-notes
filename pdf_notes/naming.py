"""Dateinamen nach Vorlage, deutsch oder englisch.

Platzhalter: {Titel} {Instrument} {Instrumentname} {Stimmung} {Stimme} {Schlüssel} {Komponist} {Seite}
{Instrument} ist die vollständige Bezeichnung ("Solo-Kornett in B (Violinschlüssel)"), {Instrumentname}
nur der Name ("Kornett"). Leere Felder fallen samt Trennzeichen weg.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional

from .instruments import PartLabel

DEFAULT_TEMPLATE = "{Titel} - {Instrument} - {Stimme}"
FIELDS = ["Titel", "Instrument", "Instrumentname", "Stimmung", "Stimme", "Schlüssel", "Komponist", "Seite"]
TEMPLATE_EXAMPLES = [
    DEFAULT_TEMPLATE,
    "{Instrument} - {Stimme} - {Titel}",
    "{Titel} ({Instrumentname} {Stimme})",
]

EN_NAMES: Dict[str, str] = {
    "Flöte": "Flute", "Oboe": "Oboe", "Englischhorn": "English Horn", "Fagott": "Bassoon",
    "Klarinette": "Clarinet", "Altklarinette": "Alto Clarinet", "Bassklarinette": "Bass Clarinet",
    "Saxophon": "Saxophone", "Sopransaxophon": "Soprano Saxophone", "Altsaxophon": "Alto Saxophone",
    "Tenorsaxophon": "Tenor Saxophone", "Baritonsaxophon": "Baritone Saxophone", "Flügelhorn": "Flugelhorn",
    "Bassflügelhorn": "Bass Flugelhorn", "Trompete": "Trumpet", "Basstrompete": "Bass Trumpet",
    "Kornett": "Cornet", "Horn": "Horn", "Tenorhorn": "Tenor Horn", "Bariton": "Baritone",
    "Posaune": "Trombone", "Bassposaune": "Bass Trombone", "Kontrabass": "String Bass",
    "Schlagzeug": "Percussion", "Kleine Trommel": "Snare Drum", "Große Trommel": "Bass Drum",
    "Pauken": "Timpani", "Becken": "Cymbals", "Glockenspiel": "Glockenspiel", "Xylophon": "Xylophone",
    "Singstimme": "Voice", "Partitur": "Full Score", "Direktion": "Conductor", "Violine": "Violin",
    "Harfe": "Harp", "Gitarre": "Guitar", "Klavier": "Piano", "Akkordeon": "Accordion",
}
EN_TUNINGS = {"B": "Bb", "Es": "Eb", "As": "Ab"}
EN_CLEFS = {"Violinschlüssel": "Treble Clef", "Bassschlüssel": "Bass Clef"}
_ORDINAL = {1: "1st", 2: "2nd", 3: "3rd"}


@dataclass
class Naming:
    template: str = DEFAULT_TEMPLATE
    language: str = "de"  # Instrumentnamen und Stimmen: "de" | "en"
    tuning_style: str = "de"  # "de": B/Es/As, "en": Bb/Eb/Ab

    @property
    def english(self) -> bool:
        return self.language == "en"


def unknown_fields(template: str) -> List[str]:
    return [name for name in re.findall(r"\{([^{}]*)\}", template) if name not in FIELDS]


def tuning_text(tuning: str, naming: Naming) -> str:
    return EN_TUNINGS.get(tuning, tuning) if naming.tuning_style == "en" else tuning


def instrument_name(instrument: str, naming: Naming) -> str:
    return EN_NAMES.get(instrument, instrument) if naming.english else instrument


def instrument_text(label: PartLabel, naming: Naming) -> str:
    name = instrument_name(label.instrument, naming)
    if label.solo:
        name = f"Solo {name}" if naming.english else f"Solo-{name}"
    if label.tuning:
        name += f" in {tuning_text(label.tuning, naming)}"
    if label.clef:
        name += f" ({EN_CLEFS.get(label.clef, label.clef) if naming.english else label.clef})"
    return name


def voice_text(voice: str, naming: Naming) -> str:
    if not voice:
        return ""
    numbers = voice.split("+")
    if naming.english:
        return " & ".join(_ORDINAL.get(int(n), f"{n}th") for n in numbers)
    return "+".join(f"{n}." for n in numbers) + " Stimme"


def sanitize(value: str) -> str:
    """Nur Zeichen, die in Windows-Dateinamen erlaubt sind."""
    cleaned = re.sub(r"[^\wÄÖÜäöüß\-+ .()'’&,]+", "", value or "")
    return re.sub(r"\s+", " ", cleaned).strip(" .")


def _tidy(text: str) -> str:
    """Leere Felder samt überzähliger Trennzeichen entfernen."""
    text = re.sub(r"\(\s*\)", "", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"\s+\)", ")", text)
    text = re.sub(r"\s*([-–_,])\s*(?:[-–_,]\s*)+", r" \1 ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip(" -–_,")


def part_fields(title: str, label: Optional[PartLabel], kind: str, page_label: str, composer: str,
                naming: Naming) -> Dict[str, str]:
    fields = dict.fromkeys(FIELDS, "")
    fields.update(Titel=title or "Unbekanntes Werk", Komponist=composer, Seite=page_label)
    if kind == "roster":
        fields["Instrument"] = fields["Instrumentname"] = "Instrumentation" if naming.english else "Besetzungsliste"
    elif label is None:
        fields["Instrument"] = fields["Instrumentname"] = "Unknown" if naming.english else "Unbekannt"
        fields["Stimme"] = f"{'Page' if naming.english else 'Seite'} {page_label}"
    else:
        fields.update(
            Instrument=instrument_text(label, naming),
            Instrumentname=instrument_name(label.instrument, naming),
            Stimmung=tuning_text(label.tuning, naming),
            Stimme=voice_text(label.voice, naming),
            Schlüssel=EN_CLEFS.get(label.clef, label.clef) if naming.english else label.clef,
        )
    return fields


def render(template: str, fields: Dict[str, str]) -> str:
    text = re.sub(r"\{([^{}]*)\}", lambda m: sanitize(fields.get(m.group(1), "")), template)
    return sanitize(_tidy(text)) or "Unbenannt"


def part_filename(title: str, part, naming: Naming, composer: str = "") -> str:
    """Dateiname (ohne Endung) einer Stimme; ``part`` ist ein ``core.Part``."""
    name = render(naming.template, part_fields(title, part.label, part.kind, part.page_label, composer, naming))
    return f"{name} ({part.copy_number})" if part.copy_number > 1 else name
