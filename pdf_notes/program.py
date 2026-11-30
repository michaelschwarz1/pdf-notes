"""Programm: Mappen pro Stimme, Besetzung der Kapelle und Verteilung an die Musiker.

Ein Programm ist eine geordnete Liste von Stücken (z. B. "Jahresprogramm 2026"). Für eine gesuchte
Stimme (``PartSpec``) wird in jedem Stück die passende Stimme ausgewählt – für eine Mappe mit allen
Stücken in Programmreihenfolge oder für den Ordner eines Musikers.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Dict, Iterator, List, Optional, Sequence, Tuple

from .export import TabletPages, append_units, unique_path
from .instruments import CATALOG, PartLabel, renamed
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
        # Eigene Bezeichnungen gelten auch hier: "Kornett" in der Besetzung sucht dann "Flügelhorn".
        return PartSpec(renamed(self.instrument), self.tuning, self.voice, self.clef, self.solo)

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


def select_part(result: "DocumentResult", spec: PartSpec,
                parts: Optional[Sequence["Part"]] = None) -> Optional["Part"]:
    """Die am besten passende Stimme dieses Stücks (ohne Kopien), oder None.

    ``parts`` (Ergebnis von ``result.assemble()``) spart das erneute Zusammensetzen bei vielen Abfragen."""
    if parts is None:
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

    def release(self, result: "DocumentResult") -> None:
        """Ein Stück schließen, sobald es nicht mehr gebraucht wird (spart Speicher bei vielen Stücken)."""
        document = self._open.pop(id(result), None)
        if document is not None:
            document.close()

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


def book_contents(results: Sequence["DocumentResult"], specs: Sequence[PartSpec],
                  parts_of: Optional[Callable[["DocumentResult"], Sequence["Part"]]] = None,
                  ) -> Tuple[List[Tuple["DocumentResult", List["Part"]]], List[str]]:
    """Welche Stimmen kommen aus welchem Stück in die Mappe (Programmreihenfolge), und welche Stücke fehlen?"""
    entries, missing = [], []
    for result in results:
        available = parts_of(result) if parts_of else None
        parts: List["Part"] = []
        for spec in specs:
            part = select_part(result, spec, available)
            if part is not None and all(part is not p for p in parts):
                parts.append(part)
        if parts:
            entries.append((result, parts))
        else:
            missing.append(result.title)
    return entries, missing


def book_subject(specs: Sequence[PartSpec], naming: Naming) -> str:
    return " / ".join(spec.display(naming) for spec in specs)


def book_metadata(program_name: str, subject: str) -> dict:
    return {"title": f"{program_name} – {subject}", "subject": subject, "creator": "PDF-Notes"}


def write_book_file(path: Path, entries: Sequence[Tuple["DocumentResult", Sequence[Sequence[int]]]], metadata: dict,
                    documents: _Documents, optimize: bool = False) -> None:
    """Schreibt eine Mappe: je Stück ein Lesezeichen, dann die Seiten (Scan-Indizes) der Stimmen."""
    import fitz  # type: ignore

    book = fitz.open()
    toc = []
    for result, page_groups in entries:
        toc.append([1, result.title, len(book) + 1])
        for pages in page_groups:
            append_units(book, documents.get(result), [result.scans[i] for i in pages], optimize, documents.tablet)
    if len(book):
        book.set_toc(toc)
        book.set_metadata({**book.metadata, **metadata})
        path.parent.mkdir(parents=True, exist_ok=True)
        book.save(path, garbage=3, deflate=True)
    book.close()


def write_book(results: Sequence["DocumentResult"], specs: Sequence[PartSpec], path: Path, program_name: str,
               documents: _Documents, naming: Naming, optimize: bool = False, subject: str = "") -> BookResult:
    """Eine PDF mit den Stimmen ``specs`` aus allen Stücken (Programmreihenfolge), Lesezeichen pro Stück.

    Mehrere ``specs`` für einen Musiker, der z. B. Flügelhorn und Trompete spielt.
    """
    entries, missing = book_contents(results, specs)
    subject = subject or book_subject(specs, naming)
    write_book_file(path, [(result, [p.pages for p in parts]) for result, parts in entries],
                    book_metadata(program_name, subject), documents, optimize)
    return BookResult(path, specs[0], [result.title for result, _ in entries], missing)


def book_paths(folder: Path, program_name: str, specs: Sequence[PartSpec], naming: Naming,
               used: Optional[set] = None) -> List[Tuple[PartSpec, Path]]:
    """Dateipfade der Mappen pro Stimme (Doppelte bekommen " (2)")."""
    used = used if used is not None else set()
    return [(spec, unique_path(folder / f"{sanitize(program_name)} - {sanitize(spec.display(naming))}.pdf", used))
            for spec in specs]


def write_books(results: Sequence["DocumentResult"], export_dir: Path, program_name: str,
                naming: Optional[Naming] = None, optimize: bool = False,
                specs: Optional[Sequence[PartSpec]] = None) -> List[BookResult]:
    """Eine Mappe pro Stimme des Programms im Unterordner "Mappen"."""
    naming = naming or Naming()
    documents = _Documents()
    specs = specs if specs is not None else program_specs(results)
    try:
        if optimize:
            documents.prepare_tablet(results, specs)
        return [
            write_book(results, [spec], path, program_name, documents, naming, optimize)
            for spec, path in book_paths(export_dir / "Mappen", program_name, specs, naming)
        ]
    finally:
        documents.close()


def group_by_name(musicians: Sequence[Musician]) -> Dict[str, List[Musician]]:
    """Ein Musiker kann mehrere Zeilen haben (z. B. Flügelhorn und Trompete)."""
    groups: Dict[str, List[Musician]] = {}
    for musician in musicians:
        groups.setdefault(musician.name.strip(), []).append(musician)
    return groups


@dataclass
class MusicianItem:
    """Ein Schritt der Musikerordner: ``kind`` ist "part" (Stimme), "missing" (keine passende Stimme) oder "book"."""

    kind: str
    name: str
    path: Optional[Path] = None
    result: Optional["DocumentResult"] = None
    musician: Optional[Musician] = None
    part: Optional["Part"] = None
    rows: Sequence[Musician] = ()


def musician_items(results: Sequence["DocumentResult"], musicians: Sequence[Musician], export_dir: Path,
                   naming: Naming, program_name: str = "", with_book: bool = False,
                   parts_of: Optional[Callable[["DocumentResult"], Sequence["Part"]]] = None) -> Iterator[MusicianItem]:
    """Reihenfolge, Auswahl und Pfade der Musikerordner. Gemeinsame Grundlage von Schreiber und Planer."""
    used: set = set()
    for name, rows in group_by_name(musicians).items():
        folder = export_dir / "Musiker" / (sanitize(name) or "Unbenannt")
        for result in results:
            written: List["Part"] = []
            available = parts_of(result) if parts_of else None
            for musician in rows:
                part = select_part(result, musician.spec, available)
                if part is None:
                    yield MusicianItem("missing", name, result=result, musician=musician)
                    continue
                if any(part is p for p in written):
                    continue  # zwei Zeilen, dieselbe Stimme (z. B. "1.+2.")
                written.append(part)
                path = unique_path(folder / f"{part_filename(result.title, part, naming, result.composer)}.pdf", used)
                yield MusicianItem("part", name, path, result, musician, part)
        if with_book and program_name:
            yield MusicianItem("book", name, unique_path(folder / f"{sanitize(program_name)} - {sanitize(name)}.pdf",
                                                         used), rows=rows)


def musician_part_metadata(result: "DocumentResult", musician: Musician, naming: Naming) -> dict:
    return {"title": result.title, "author": result.composer, "subject": musician.spec.display(naming),
            "creator": "PDF-Notes"}


def write_musician_folders(results: Sequence["DocumentResult"], musicians: Sequence[Musician], export_dir: Path,
                           naming: Optional[Naming] = None, optimize: bool = False,
                           program_name: str = "", with_book: bool = False) -> List[Tuple[Musician, str]]:
    """Ordner "Musiker/<Name>" mit den Stimmen jedes Musikers; liefert fehlende (Musiker, Stück)."""
    import fitz  # type: ignore

    naming = naming or Naming()
    missing: List[Tuple[Musician, str]] = []
    documents = _Documents()
    try:
        if optimize:
            documents.prepare_tablet(results, [m.spec for m in musicians])
        for item in musician_items(results, musicians, export_dir, naming, program_name, with_book):
            if item.kind == "missing":
                missing.append((item.musician, item.result.title))
            elif item.kind == "part":
                item.path.parent.mkdir(parents=True, exist_ok=True)
                document = fitz.open()
                append_units(document, documents.get(item.result), [item.result.scans[i] for i in item.part.pages],
                             optimize, documents.tablet)
                document.set_metadata({**document.metadata,
                                       **musician_part_metadata(item.result, item.musician, naming)})
                document.save(item.path, garbage=3, deflate=True)
                document.close()
            else:
                write_book(results, [m.spec for m in item.rows], item.path, program_name, documents, naming,
                           optimize, subject=item.name)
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
