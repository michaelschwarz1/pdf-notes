"""Übersicht (CSV) und Vollständigkeitsprüfung gegen die Besetzungsliste im PDF."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional, Sequence

from .instruments import PartLabel, parse_part_label
from .naming import Naming, instrument_text, voice_text

if TYPE_CHECKING:  # pragma: no cover
    from .core import DocumentResult, Part
    from .export import ExportedPart

# Im Blasorchester gleichbedeutend verwendete Bezeichnungen. Kornett-Stimmen (v. a. aus amerikanischen und
# britischen Ausgaben) spielen bei uns die Flügelhörner.
EQUIVALENT = [{"Bass", "Tuba"}, {"Bariton", "Euphonium"}, {"Kornett", "Flügelhorn"}]
ROSTER_ENTRY = re.compile(r"^\s*(\d{1,2})\s*[xX×]\s+(.+?)\s*$")


def same_instrument(a: str, b: str) -> bool:
    return a == b or any(a in group and b in group for group in EQUIVALENT)


def compatible(wanted: PartLabel, found: PartLabel) -> bool:
    """Passt eine gefundene Stimme zu einer gesuchten? Fehlende Angaben gelten als passend."""
    def same(x: str, y: str) -> bool:
        return not x or not y or x == y

    voices_found = set(found.voice.split("+")) if found.voice else set()
    voice_ok = not wanted.voice or not voices_found or bool(set(wanted.voice.split("+")) & voices_found)
    return (
        same_instrument(wanted.instrument, found.instrument)
        and same(wanted.tuning, found.tuning)
        and same(wanted.clef, found.clef)
        and wanted.solo == found.solo
        and voice_ok
    )


@dataclass
class RosterEntry:
    count: int
    text: str
    label: Optional[PartLabel]


@dataclass
class RosterCheck:
    entry: RosterEntry
    found: int

    @property
    def status(self) -> str:
        if self.entry.label is None:
            return "nicht lesbar"
        if self.found == 0:
            return "fehlt"
        if self.found < self.entry.count:
            return f"zu wenig ({self.found} von {self.entry.count})"
        return "vorhanden"

    @property
    def ok(self) -> bool:
        return self.status == "vorhanden"


def roster_entries(result: "DocumentResult") -> List[RosterEntry]:
    """Zeilen wie "4 x Flöte in C" von den Besetzungslisten-Seiten des Stücks."""
    entries: List[RosterEntry] = []
    for scan in result.scans:
        if not scan.is_roster:
            continue  # einzelne "54 x …"-Treffer im Notenbild sind keine Besetzungsliste
        lines = scan.header.roster + (scan.full.roster if scan.full else [])
        for line in dict.fromkeys(lines):  # Reihenfolge behalten, Doppelte (Kopf + ganze Seite) entfernen
            match = ROSTER_ENTRY.match(line)
            if match:
                label = parse_part_label(match.group(2))
                entries.append(RosterEntry(int(match.group(1)), match.group(2), label if label and label.score >= 0.75 else None))
    return entries


def check_roster(result: "DocumentResult") -> List[RosterCheck]:
    """Für jede Zeile der Besetzungsliste: Wie viele passende Stimmen (inkl. Kopien) wurden gefunden?"""
    _, parts = result.assemble()
    labels = [p.label for p in parts if p.label is not None]
    return [
        RosterCheck(entry, sum(compatible(entry.label, found) for found in labels) if entry.label else 0)
        for entry in roster_entries(result)
    ]


# --- CSV ------------------------------------------------------------------------


def _write_csv(path: Path, header: Sequence[str], rows: Sequence[Sequence[object]]) -> None:
    # Semikolon und UTF-8 mit BOM: So öffnet ein deutsches Excel die Datei direkt mit Umlauten.
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=";")
        writer.writerow(header)
        writer.writerows(rows)


def write_overview(results: Sequence["DocumentResult"], path: Path, naming: Optional[Naming] = None,
                   exported: Sequence["ExportedPart"] = ()) -> None:
    """Eine Zeile pro Stimme aller Stücke: Was gibt es, wo kommt es her, wo liegt die Datei?"""
    naming = naming or Naming()
    # Stabiler Schlüssel (Stück, Seiten der Stimme): ``assemble()`` liefert jedes Mal neue Part-Objekte.
    files: Dict[tuple, str] = {
        (id(e.result) if e.result is not None else e.title, tuple(e.part.pages)):
            ", ".join(str(p.relative_to(path.parent)) if p.is_relative_to(path.parent) else str(p) for p in e.paths)
        for e in exported
    }
    rows = []
    for result in results:
        analyses, parts = result.assemble()
        by_page = {a.page_label: a for a in analyses}
        for part in parts:
            label = part.label
            first = by_page.get(part.page_label)
            rows.append([
                result.title,
                result.composer,
                instrument_text(label, naming) if label else ("Besetzungsliste" if part.kind == "roster" else "Unbekannt"),
                label.tuning if label else "",
                voice_text(label.voice, naming) if label else "",
                part.copy_number if part.copy_number > 1 else "",
                len(part.pages),
                ", ".join(result.scans[i].page_label for i in part.pages),
                result.name,
                "ja" if first is not None and first.needs_review else "",
                files.get((id(result), tuple(part.pages)), files.get((result.title, tuple(part.pages)), "")),
            ])
    _write_csv(path, ["Stück", "Komponist", "Stimme", "Stimmung", "Nr.", "Kopie", "Seiten", "Seiten im Original",
                      "Quelle", "Prüfen", "Datei"], rows)


def write_roster_report(results: Sequence["DocumentResult"], path: Path) -> int:
    """Abgleich mit den Besetzungslisten; liefert die Zahl der Abweichungen."""
    rows, problems = [], 0
    for result in results:
        for check in check_roster(result):
            problems += not check.ok
            rows.append([result.title, check.entry.count, check.entry.text, check.found, check.status])
    _write_csv(path, ["Stück", "Anzahl laut Liste", "Besetzungsliste", "Gefunden", "Status"], rows)
    return problems
