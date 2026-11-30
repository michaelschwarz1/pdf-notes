"""Exportplan: Welche Dateien entstehen, mit welchem Namen, Inhalt und welchen Metadaten?

``plan_export`` berechnet alles, ohne zu rendern oder zu schreiben (schnell genug für eine Live-Vorschau);
``execute_plan`` schreibt genau diesen Plan. Planer und Schreiber nutzen dieselben Namens- und Pfadfunktionen
(``export.part_targets``, ``program.book_paths``, ``program.musician_items`` …), deshalb entsprechen die
geplanten Pfade den tatsächlich geschriebenen Dateien.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Dict, List, Optional, Sequence, Tuple

from .export import (
    ExportedPart, ExportOptions, export_root, export_unit_as_png, export_units_as_pdf, part_metadata, part_subject,
    part_targets, selected_parts,
)
from .program import (
    Musician, _Documents, book_contents, book_metadata, book_paths, book_subject, musician_items,
    musician_part_metadata, program_specs, select_part, write_book_file,
)
from .reports import check_roster, write_overview, write_roster_report

if TYPE_CHECKING:  # pragma: no cover
    from .core import DocumentResult, PageAnalysis, Part

KINDS = ("part", "book", "musician_part", "musician_book", "report")
OVERVIEW_NAME = "Übersicht.csv"
ROSTER_REPORT_NAME = "Vollständigkeit.csv"

Source = List[Tuple[int, List[int]]]  # (Index in ``results``, Seitenindizes in ``result.scans``)
Progress = Callable[[int, int, str], None]  # (erledigt, gesamt, Text)


@dataclass
class PlannedFile:
    """Eine Ausgabedatei des Exports."""

    path: Path  # relativ zum Exportordner
    kind: str  # part | book | musician_part | musician_book | report
    piece: Optional[str] = None  # Stücktitel (None bei Mappen und Berichten)
    part_label: str = ""  # Anzeigetext der Stimme, z. B. "Flöte in C – 1. Stimme"; bei Berichten die Bezeichnung
    musician: Optional[str] = None  # Musikername (nur Musikerordner)
    source: Source = field(default_factory=list)  # Einzelstimme: ein Eintrag; Mappe: ein Eintrag je Stück
    metadata: dict = field(default_factory=dict)  # so, wie es in die PDF geschrieben wird (PNG/CSV: leer)
    warnings: List[str] = field(default_factory=list)  # kurze Texte, z. B. "Seite 9 ungeprüft"
    origin: str = ""  # Herkunft als Text, z. B. "Seite 3, 4" oder "5 Stücke, 18 Seiten"
    part: Optional["Part"] = field(default=None, repr=False, compare=False)  # Stimme (nur kind "part")

    @property
    def folder(self) -> str:
        """Ordner relativ zum Exportordner mit "/" als Trenner; "" für die oberste Ebene."""
        parent = self.path.parent.as_posix()
        return "" if parent == "." else parent

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def page_count(self) -> int:
        return sum(len(pages) for _, pages in self.source)


@dataclass
class ExportPlan:
    files: List[PlannedFile] = field(default_factory=list)
    missing: List[Tuple[str, Musician]] = field(default_factory=list)  # (Stück, Musiker) ohne passende Stimme
    options: ExportOptions = field(default_factory=ExportOptions)
    musician_names: List[str] = field(default_factory=list)  # alle Musikerordner (auch ohne Dateien)

    def count(self, kind: Optional[str] = None) -> int:
        return len(self.files) if kind is None else sum(1 for f in self.files if f.kind == kind)

    def paths(self) -> List[Path]:
        return [f.path for f in self.files]

    def warning_count(self) -> int:
        """Anzahl Dateien mit mindestens einem Hinweis."""
        return sum(1 for f in self.files if f.warnings)

    def by_folder(self) -> Dict[str, List[PlannedFile]]:
        """Dateien je Ordner ("" = Exportordner selbst, steht zuerst); Ordner alphabetisch, Dateien in Planreihenfolge."""
        groups: Dict[str, List[PlannedFile]] = {}
        for file in self.files:
            groups.setdefault(file.folder, []).append(file)
        return {key: groups[key] for key in sorted(groups, key=lambda k: (k != "", k.lower()))}

    def by_musician(self) -> Dict[str, List[PlannedFile]]:
        """Dateien je Musiker (Einzelstimmen und persönliche Mappe) in Besetzungsreihenfolge."""
        groups: Dict[str, List[PlannedFile]] = {name: [] for name in self.musician_names}
        for file in self.files:
            if file.musician is not None:
                groups.setdefault(file.musician, []).append(file)
        return groups


# --- Planen ---------------------------------------------------------------------


def _unchecked(analyses: Sequence["PageAnalysis"], result: "DocumentResult", pages: Sequence[int],
               prefix: str = "") -> List[str]:
    labels = [result.scans[i].page_label for i in pages if analyses[i].needs_review]
    if not labels:
        return []
    word = "Seite" if len(labels) == 1 else "Seiten"
    return [f"{prefix}{word} {', '.join(labels)} ungeprüft"]


def _pages_text(result: "DocumentResult", pages: Sequence[int]) -> str:
    labels = [result.scans[i].page_label for i in pages]
    return ("Seite " if len(labels) == 1 else "Seiten ") + ", ".join(labels)


def plan_export(results: Sequence["DocumentResult"], ordered: Optional[Sequence["DocumentResult"]] = None,
                musicians: Optional[Sequence[Musician]] = None,
                options: Optional[ExportOptions] = None) -> ExportPlan:
    """Alle Ausgabedateien eines Exports, ohne etwas zu rendern oder zu schreiben.

    ``results``: alle Stücke (Reihenfolge der Dateiliste, bestimmt Einzelstimmen und Übersicht);
    ``ordered``: dieselben Stücke in Programmreihenfolge (für Mappen und Musikerordner; Standard ``results``);
    ``musicians``: Besetzung (Standard ``options.musicians``).
    """
    options = options or ExportOptions()
    ordered = list(results if ordered is None else ordered)
    musicians = list(options.musicians if musicians is None else musicians)
    naming = options.naming
    program = options.program
    index = {id(result): i for i, result in enumerate(results)}
    if any(id(result) not in index for result in ordered):  # pragma: no cover - Programmierfehler des Aufrufers
        raise ValueError("ordered enthält ein Stück, das nicht in results steht")

    assembled: Dict[int, Tuple[List["PageAnalysis"], List["Part"]]] = {}

    def assemble(result: "DocumentResult") -> Tuple[List["PageAnalysis"], List["Part"]]:
        if id(result) not in assembled:
            assembled[id(result)] = result.assemble()
        return assembled[id(result)]

    def parts_of(result: "DocumentResult") -> List["Part"]:
        return assemble(result)[1]

    plan = ExportPlan(options=options)
    files = plan.files
    png = str(options.export_format).lower() == "png"

    # Einzelstimmen
    if options.parts:
        used: set = set()
        for i, result in enumerate(results):
            analyses, all_parts = assemble(result)
            parts = selected_parts(all_parts, options.skip_copies)
            skipped: Dict[str, int] = {}
            if options.skip_copies:
                for part in all_parts:
                    if part.copy_number > 1:
                        base = part.name[: -len(f" ({part.copy_number})")] if part.name.endswith(
                            f" ({part.copy_number})") else part.name
                        skipped[base] = skipped.get(base, 0) + 1
            root = export_root(Path(), result.title, options.group_by_title)
            for target in part_targets(result, parts, root, naming, options.export_format,
                                       options.group_by_instrument, used):
                part = target.part
                extra = skipped.get(part.name, 0) if part.copy_number == 1 else 0
                for k, path in enumerate(target.paths):
                    pages = [part.pages[k]] if png else list(part.pages)
                    warnings = _unchecked(analyses, result, pages)
                    if part.kind == "unknown":
                        warnings.append("Stimme nicht erkannt")
                    if extra and k == 0:
                        warnings.append("Kopie übersprungen" if extra == 1 else f"{extra} Kopien übersprungen")
                    label = part_subject(part, naming) + (f" ({part.copy_number})" if part.copy_number > 1 else "")
                    meta = {}
                    if options.metadata and not png:
                        meta = part_metadata(result.title, result.composer, part, naming)
                    files.append(PlannedFile(path, "part", result.title, label, None, [(i, pages)], meta, warnings,
                                             _pages_text(result, pages), part))

    # Übersicht und Vollständigkeitsbericht
    if options.reports:
        files.append(PlannedFile(Path(OVERVIEW_NAME), "report", None, "Übersicht aller Stimmen"))
        if any(check_roster(result) for result in results):
            files.append(PlannedFile(Path(ROSTER_REPORT_NAME), "report", None, "Abgleich mit der Besetzungsliste"))

    # Mappen pro Stimme des Programms
    if options.books:
        specs = program_specs(ordered)
        for spec, path in book_paths(Path("Mappen"), program, specs, naming):
            entries, missing_pieces = book_contents(ordered, [spec], parts_of)
            if not entries:
                continue  # wie beim Schreiben: nichts zu speichern (der Name bleibt trotzdem vergeben)
            source = [(index[id(result)], [i for p in parts for i in p.pages]) for result, parts in entries]
            warnings = []
            for result, parts in entries:
                warnings += _unchecked(assemble(result)[0], result, [i for p in parts for i in p.pages],
                                       f"{result.title}: ")
            if missing_pieces:
                warnings.append("Keine Stimme in: " + ", ".join(missing_pieces))
            files.append(PlannedFile(path, "book", None, spec.display(naming), None, source,
                                     book_metadata(program, spec.display(naming)), warnings,
                                     _book_origin(source, results)))

    # Musikerordner
    if musicians:
        for result in ordered:
            for musician in musicians:
                if select_part(result, musician.spec, parts_of(result)) is None:
                    plan.missing.append((result.title, musician))
    if options.musician_folders and musicians:
        plan.musician_names = list(dict.fromkeys(m.name.strip() for m in musicians))
        for item in musician_items(ordered, musicians, Path(), naming, program, options.musician_books, parts_of):
            if item.kind == "part":
                result, part = item.result, item.part
                i = index[id(result)]
                files.append(PlannedFile(
                    item.path, "musician_part", result.title, part_subject(part, naming), item.name,
                    [(i, list(part.pages))], musician_part_metadata(result, item.musician, naming),
                    _unchecked(assemble(result)[0], result, part.pages), _pages_text(result, part.pages)))
            elif item.kind == "book":
                specs = [m.spec for m in item.rows]
                entries, missing_pieces = book_contents(ordered, specs, parts_of)
                if not entries:
                    continue
                source = [(index[id(result)], [i for p in parts for i in p.pages]) for result, parts in entries]
                warnings = []
                for result, parts in entries:
                    warnings += _unchecked(assemble(result)[0], result, [i for p in parts for i in p.pages],
                                           f"{result.title}: ")
                if missing_pieces:
                    warnings.append("Keine Stimme in: " + ", ".join(missing_pieces))
                files.append(PlannedFile(item.path, "musician_book", None, book_subject(specs, naming), item.name,
                                         source, book_metadata(program, item.name), warnings,
                                         _book_origin(source, results)))
    return plan


def _book_origin(source: Source, results: Sequence["DocumentResult"]) -> str:
    pages = sum(len(p) for _, p in source)
    return f"{len(source)} {'Stück' if len(source) == 1 else 'Stücke'}, {pages} {'Seite' if pages == 1 else 'Seiten'}"


# --- Schreiben ------------------------------------------------------------------


def execute_plan(plan: ExportPlan, results: Sequence["DocumentResult"], output_dir: str | Path,
                 options: Optional[ExportOptions] = None, progress: Optional[Progress] = None,
                 ) -> Tuple[List[Path], List[str]]:
    """Schreibt genau die Dateien des Plans nach ``output_dir``.

    Liefert (tatsächlich geschriebene Pfade, Fehlertexte). Ein Fehler bei einer Datei bricht den Rest nicht ab.
    ``progress(erledigt, gesamt, Text)`` wird vor und nach jeder Datei aufgerufen.
    """
    options = options or plan.options
    output_dir = Path(output_dir)
    written: List[Path] = []
    errors: List[str] = []
    total = len(plan.files)

    # Wie oft braucht welches Stück noch seine Datei, und welche Einheiten braucht es (für Tablet-Aufbereitung)?
    remaining: Dict[int, int] = {}
    units: Dict[int, list] = {}
    for file in plan.files:
        for doc, pages in file.source:
            remaining[doc] = remaining.get(doc, 0) + 1
            units.setdefault(doc, []).extend(results[doc].scans[i] for i in pages)
    prepared: set = set()
    documents = _Documents()

    def open_document(doc: int):
        document = documents.get(results[doc])
        if options.optimize and doc not in prepared:
            prepared.add(doc)
            documents.tablet.prepare(document, units[doc])
        return document

    exported: Dict[int, ExportedPart] = {}  # für die Übersicht: eine Stimme, ggf. mehrere Dateien

    def write(file: PlannedFile) -> None:
        target = output_dir / file.path
        if file.kind == "part":
            doc, pages = file.source[0]
            result = results[doc]
            document = open_document(doc)
            target.parent.mkdir(parents=True, exist_ok=True)
            scans = [result.scans[i] for i in pages]
            if target.suffix.lower() == ".png":
                export_unit_as_png(document, scans[0], target, options.optimize, documents.tablet)
            else:
                export_units_as_pdf(document, scans, target, file.metadata or None, options.optimize,
                                    documents.tablet)
            entry = exported.setdefault(id(file.part), ExportedPart(result.title, file.part, [], result))
            entry.paths.append(target)
        elif file.kind == "report":
            if file.path.name == OVERVIEW_NAME:
                write_overview(results, target, options.naming, list(exported.values()))
            else:
                write_roster_report(results, target)
        elif file.kind == "musician_part":
            import fitz  # type: ignore

            from .export import append_units

            doc, pages = file.source[0]
            document = open_document(doc)
            target.parent.mkdir(parents=True, exist_ok=True)
            new = fitz.open()
            append_units(new, document, [results[doc].scans[i] for i in pages], options.optimize, documents.tablet)
            new.set_metadata({**new.metadata, **file.metadata})
            new.save(target, garbage=3, deflate=True)
            new.close()
        else:  # book | musician_book
            for doc, _ in file.source:
                open_document(doc)
            write_book_file(target, [(results[doc], [pages]) for doc, pages in file.source], file.metadata, documents,
                            options.optimize)

    try:
        if progress:
            progress(0, total, "")
        for done, file in enumerate(plan.files, start=1):
            try:
                write(file)
                written.append(output_dir / file.path)
            except Exception as exc:  # noqa: BLE001 - jede Datei einzeln, der Rest läuft weiter
                errors.append(f"{file.path.as_posix()}: {exc}")
            finally:
                for doc, _ in file.source:
                    remaining[doc] -= 1
                    if remaining[doc] <= 0:
                        documents.release(results[doc])
            if progress:
                progress(done, total, file.name)
    finally:
        documents.close()
    return written, errors


__all__ = ["ExportOptions", "ExportPlan", "KINDS", "PlannedFile", "execute_plan", "plan_export"]
