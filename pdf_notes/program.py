"""Programm: Mappen pro Stimme, Besetzung der Kapelle und Verteilung an die Musiker.

Ein Programm ist eine geordnete Liste von Stücken (z. B. "Jahresprogramm 2026"). Für eine gesuchte
Stimme (``PartSpec``) wird in jedem Stück die passende Stimme ausgewählt – für eine Mappe mit allen
Stücken in Programmreihenfolge oder für den Ordner eines Musikers.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional, Sequence, Tuple

from .export import TabletPages, append_units, unique_path
from .instruments import CATALOG, PartLabel
from .naming import Naming, instrument_text, part_filename, sanitize, voice_text
from .reports import compatible, same_instrument
from .sources import open_document

if TYPE_CHECKING:  # pragma: no cover
    from .core import DocumentResult, Part

_ORDER = {name: index for index, name in enumerate(CATALOG)}


@dataclass(frozen=True)
class PartSpec:
    """Gesuchte Stimme, z. B. Horn in F, 3. Stimme."""

    instrument: str
    tuning: str = ""
    voice: str = ""
    clef: str = ""
    solo: bool = False

    def label(self) -> PartLabel:
        return PartLabel(self.instrument, self.voice, self.tuning, 1.0, "", self.clef, self.solo)

    def display(self, naming: Optional[Naming] = None) -> str:
        naming = naming or Naming()
        voice = voice_text(self.voice, naming)
        text = instrument_text(self.label(), naming)
        return f"{text} - {voice}" if voice else text

    def sort_key(self) -> tuple:
        return (_ORDER.get(self.instrument, len(_ORDER)), self.instrument, self.solo, self.tuning, self.clef,
                self.voice)


@dataclass
class Musician:
    name: str
    instrument: str
    tuning: str = ""
    voice: str = ""
    clef: str = ""
    solo: bool = False

    @property
    def spec(self) -> PartSpec:
        return PartSpec(self.instrument, self.tuning, self.voice, self.clef, self.solo)

    @classmethod
    def from_dict(cls, data: dict) -> Optional["Musician"]:
        try:
            return cls(str(data["name"]), str(data["instrument"]), str(data.get("tuning", "")),
                       str(data.get("voice", "")), str(data.get("clef", "")), bool(data.get("solo", False)))
        except (KeyError, TypeError):
            return None

    def to_dict(self) -> dict:
        return asdict(self)


# --- Auswahl --------------------------------------------------------------------


def _score(spec: PartSpec, label: PartLabel) -> int:
    """Je genauer die gefundene Stimme zur gesuchten passt, desto höher."""
    score = 4 if spec.instrument == label.instrument else 0  # sonst nur gleichwertig (Bass/Tuba)
    score += 2 if spec.tuning and spec.tuning == label.tuning else 0
    score += 1 if spec.clef == label.clef else 0
    voices = label.voice.split("+") if label.voice else []
    if spec.voice and voices == [spec.voice]:
        score += 3  # genau diese Stimme
    elif spec.voice and spec.voice in voices:
        score += 2  # gemeinsame Stimme wie "1.+2."
    elif not voices:
        score += 1  # Stimme ohne Nummer
    return score


def select_part(result: "DocumentResult", spec: PartSpec) -> Optional["Part"]:
    """Die am besten passende Stimme dieses Stücks (ohne Kopien), oder None."""
    _, parts = result.assemble()
    wanted = spec.label()
    candidates = [p for p in parts if p.copy_number == 1 and p.label is not None and compatible(wanted, p.label)]
    if not candidates:
        return None
    return max(candidates, key=lambda p: _score(spec, p.label))


def program_specs(results: Sequence["DocumentResult"]) -> List[PartSpec]:
    """Alle Stimmen, die im Programm vorkommen; "1.+2." ergibt eine Mappe für 1. und eine für 2."""
    specs = set()
    for result in results:
        _, parts = result.assemble()
        for part in parts:
            label = part.label
            if label is None or part.copy_number > 1:
                continue
            for voice in (label.voice.split("+") if label.voice else [""]):
                specs.add(PartSpec(label.instrument, label.tuning, voice, label.clef, label.solo))
    # Ohne Nummer ("F HORN"), aber es gibt nummerierte Stimmen: Diese Stimme kommt per Auswahl in jede
    # nummerierte Mappe (alle Hornisten spielen daraus); eine eigene Mappe wäre doppelt.
    for spec in list(specs):
        if not spec.voice and any(s.voice and s.instrument == spec.instrument and s.clef == spec.clef
                                  and s.solo == spec.solo and (not spec.tuning or s.tuning in ("", spec.tuning))
                                  for s in specs):
            specs.discard(spec)
    # Ohne Stimmung gelesen ("Klarinette 1"), aber es gibt genau eine Stimmung dafür: zusammenlegen.
    for spec in list(specs):
        if spec.tuning:
            continue
        variants = {s.tuning for s in specs if s.tuning and s.instrument == spec.instrument and s.voice == spec.voice
                    and s.clef == spec.clef and s.solo == spec.solo}
        if len(variants) == 1:
            specs.discard(spec)
    return sorted(specs, key=PartSpec.sort_key)


# --- Schreiben ------------------------------------------------------------------


class _Documents:
    """Öffnet jedes Stück nur einmal, auch wenn es in vielen Mappen vorkommt; für Tablets aufbereitete
    Seiten werden ebenfalls nur einmal erzeugt."""

    def __init__(self) -> None:
        self._open: Dict[int, object] = {}
        self.tablet = TabletPages()

    def get(self, result: "DocumentResult"):
        key = id(result)
        if key not in self._open:
            self._open[key] = open_document(result.source)
        return self._open[key]

    def prepare_tablet(self, results: Sequence["DocumentResult"], specs: Sequence[PartSpec]) -> None:
        """Alle Seiten, die in die Mappen/Ordner kommen, vorab parallel aufbereiten (je Stück ein Durchgang)."""
        for result in results:
            units = []
            for spec in specs:
                part = select_part(result, spec)
                if part is not None:
                    units += [result.scans[i] for i in part.pages]
            if units:
                self.tablet.prepare(self.get(result), units)

    def close(self) -> None:
        for document in self._open.values():
            document.close()
        self._open.clear()


@dataclass
class BookResult:
    path: Path
    spec: PartSpec
    included: List[str]
    missing: List[str]


def write_book(results: Sequence["DocumentResult"], specs: Sequence[PartSpec], path: Path, program_name: str,
               documents: _Documents, naming: Naming, optimize: bool = False, subject: str = "") -> BookResult:
    """Eine PDF mit den Stimmen ``specs`` aus allen Stücken (Programmreihenfolge), Lesezeichen pro Stück.

    Mehrere ``specs`` für einen Musiker, der z. B. Flügelhorn und Trompete spielt.
    """
    import fitz  # type: ignore

    book = fitz.open()
    toc, included, missing = [], [], []
    for result in results:
        parts = []
        for spec in specs:
            part = select_part(result, spec)
            if part is not None and all(part is not p for p in parts):
                parts.append(part)
        if not parts:
            missing.append(result.title)
            continue
        toc.append([1, result.title, len(book) + 1])
        for part in parts:
            append_units(book, documents.get(result), [result.scans[i] for i in part.pages], optimize,
                         documents.tablet)
        included.append(result.title)
    subject = subject or " / ".join(spec.display(naming) for spec in specs)
    if len(book):
        book.set_toc(toc)
        book.set_metadata({**book.metadata, "title": f"{program_name} – {subject}", "subject": subject,
                           "creator": "PDF-Notes"})
        path.parent.mkdir(parents=True, exist_ok=True)
        book.save(path, garbage=3, deflate=True)
    book.close()
    return BookResult(path, specs[0], included, missing)


def write_books(results: Sequence["DocumentResult"], export_dir: Path, program_name: str,
                naming: Optional[Naming] = None, optimize: bool = False,
                specs: Optional[Sequence[PartSpec]] = None) -> List[BookResult]:
    """Eine Mappe pro Stimme des Programms im Unterordner "Mappen"."""
    naming = naming or Naming()
    folder = export_dir / "Mappen"
    used: set = set()
    documents = _Documents()
    specs = specs if specs is not None else program_specs(results)
    try:
        if optimize:
            documents.prepare_tablet(results, specs)
        return [
            write_book(results, [spec], unique_path(folder / f"{sanitize(program_name)} - {sanitize(spec.display(naming))}.pdf",
                                                    used), program_name, documents, naming, optimize)
            for spec in specs
        ]
    finally:
        documents.close()


def group_by_name(musicians: Sequence[Musician]) -> Dict[str, List[Musician]]:
    """Ein Musiker kann mehrere Zeilen haben (z. B. Flügelhorn und Trompete)."""
    groups: Dict[str, List[Musician]] = {}
    for musician in musicians:
        groups.setdefault(musician.name.strip(), []).append(musician)
    return groups


def write_musician_folders(results: Sequence["DocumentResult"], musicians: Sequence[Musician], export_dir: Path,
                           naming: Optional[Naming] = None, optimize: bool = False,
                           program_name: str = "", with_book: bool = False) -> List[Tuple[Musician, str]]:
    """Ordner "Musiker/<Name>" mit den Stimmen jedes Musikers; liefert fehlende (Musiker, Stück)."""
    import fitz  # type: ignore

    naming = naming or Naming()
    missing: List[Tuple[Musician, str]] = []
    documents = _Documents()
    used: set = set()
    try:
        if optimize:
            documents.prepare_tablet(results, [m.spec for m in musicians])
        for name, rows in group_by_name(musicians).items():
            folder = export_dir / "Musiker" / (sanitize(name) or "Unbenannt")
            for result in results:
                written = []
                for musician in rows:
                    part = select_part(result, musician.spec)
                    if part is None:
                        missing.append((musician, result.title))
                        continue
                    if any(part is p for p in written):
                        continue  # zwei Zeilen, dieselbe Stimme (z. B. "1.+2.")
                    written.append(part)
                    path = unique_path(folder / f"{part_filename(result.title, part, naming, result.composer)}.pdf",
                                       used)
                    folder.mkdir(parents=True, exist_ok=True)
                    document = fitz.open()
                    append_units(document, documents.get(result), [result.scans[i] for i in part.pages], optimize,
                                 documents.tablet)
                    document.set_metadata({**document.metadata, "title": result.title, "author": result.composer,
                                           "subject": musician.spec.display(naming), "creator": "PDF-Notes"})
                    document.save(path, garbage=3, deflate=True)
                    document.close()
            if with_book and program_name:
                book_path = unique_path(folder / f"{sanitize(program_name)} - {sanitize(name)}.pdf", used)
                write_book(results, [m.spec for m in rows], book_path, program_name, documents, naming, optimize,
                           subject=name)
    finally:
        documents.close()
    return missing


def band_check(results: Sequence["DocumentResult"], musicians: Sequence[Musician]) -> List[Tuple[str, Musician]]:
    """Für welchen Musiker fehlt in welchem Stück die Stimme? Liste von (Stück, Musiker)."""
    return [(result.title, musician) for result in results for musician in musicians
            if select_part(result, musician.spec) is None]


__all__ = [
    "BookResult", "Musician", "PartSpec", "band_check", "program_specs", "same_instrument", "select_part",
    "write_books", "write_musician_folders",
]
