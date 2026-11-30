"""Exportplan: geplante Pfade müssen genau den tatsächlich geschriebenen Dateien entsprechen."""

import csv
import os
import tempfile
import time
import unittest
from pathlib import Path

from pdf_notes.core import DocumentResult, PageScan, classify_pages
from pdf_notes.export import ExportOptions, export_document
from pdf_notes.instruments import parse_part_label
from pdf_notes.layout import HeaderInfo
from pdf_notes.naming import Naming
from pdf_notes.plan import ExportPlan, execute_plan, plan_export
from pdf_notes.program import Musician, write_books, write_musician_folders
from pdf_notes.sources import Source

PIECES = {
    "Polka": ["1. Flöte / C", "2. Flöte / C", "Klarinette in B", "Klarinette in B", "1. Horn in F", None,
              "Tuba", "Posaune", "??"],
    "Marsch": ["1. Flöte / C", "Klarinette in B", "1. Horn in F", "Tuba", "Posaune", "Posaune"],
    "Polka ": ["Flöte in C", "Klarinette in B", "Tuba"],  # zweite Ausgabe mit gleichem Titel
}
BAND = [
    Musician("Anna Berger", "Flöte", "C", "1"),
    Musician("Ben Moser", "Klarinette", "B"),
    Musician("Cara Huber", "Horn", "F", "1"),
    Musician("Cara Huber", "Flügelhorn", "B"),  # fehlt in allen Stücken, zweite Zeile desselben Musikers
    Musician("Dora/Fux", "Tuba"),  # Sonderzeichen im Ordnernamen
    Musician("Eva Gruber", "Trompete", "B", "2"),  # fehlt überall
]


def make_result(directory: Path, title: str, labels, composer: str = "Komponist") -> DocumentResult:
    import fitz

    path = directory / (title.strip() + (" 2" if title.endswith(" ") else "") + ".pdf")
    document = fitz.open()
    scans = []
    for number, text in enumerate(labels):
        page = document.new_page(width=200, height=280)
        page.insert_text((20, 40), f"{title} {text} Seite {number + 1}", fontsize=10)
        info = HeaderInfo(phrases=[], title=title)
        info.label = parse_part_label(text) if text and text != "??" else None
        scans.append(PageScan(info, page_index=number))
    document.save(path)
    document.close()
    decisions = classify_pages(scans, title)
    return DocumentResult(Source([path], path.stem), scans, title.strip(), decisions, composer)


def make_results(directory: Path, pieces=PIECES):
    return [make_result(directory, title, labels) for title, labels in pieces.items()]


def files_below(root: Path) -> set:
    return {Path(dirpath, name).relative_to(root).as_posix().lower()
            for dirpath, _, names in os.walk(root) for name in names}


OPTION_SETS = {
    "flach": dict(),
    "pro_stueck": dict(group_by_title=True),
    "pro_instrument": dict(group_by_instrument=True),
    "stueck_instrument": dict(group_by_title=True, group_by_instrument=True),
    "ohne_kopien": dict(skip_copies=True, group_by_instrument=True),
    "png": dict(export_format="png", group_by_title=True),
    "png_optimiert": dict(export_format="png", optimize=True),
    "ohne_metadaten": dict(metadata=False, group_by_title=True),
    "englisch": dict(naming=Naming("{Instrument} - {Stimme} - {Titel}", "en", "en"), group_by_instrument=True),
    "berichte": dict(reports=True),
    "mappen": dict(parts=False, books=True, program_name="Konzert"),
    "mappen_und_stimmen": dict(books=True, program_name="Konzert", reports=True, group_by_title=True),
    "musikerordner": dict(parts=False, musician_folders=True),
    "musikerordner_mit_mappe": dict(parts=False, musician_folders=True, musician_books=True, program_name="Jahr"),
    "alles": dict(books=True, reports=True, musician_folders=True, musician_books=True, program_name="Alles",
                  group_by_title=True, group_by_instrument=True, optimize=True),
}


class PlanMatchesWrittenFiles(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.source_dir = Path(cls._tmp.name) / "quellen"
        cls.source_dir.mkdir()
        cls.results = make_results(cls.source_dir)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_planned_paths_equal_written_files(self):
        for name, values in OPTION_SETS.items():
            with self.subTest(name), tempfile.TemporaryDirectory() as tmp:
                options = ExportOptions(musicians=list(BAND), **values)
                ordered = list(reversed(self.results))
                plan = plan_export(self.results, ordered, options=options)
                written, errors = execute_plan(plan, self.results, tmp, options)
                self.assertEqual(errors, [])
                planned = [f.path.as_posix().lower() for f in plan.files]
                self.assertEqual(len(planned), len(set(planned)), "doppelte geplante Pfade")
                self.assertEqual(set(planned), files_below(Path(tmp)))
                self.assertEqual({Path(tmp, f.path) for f in plan.files}, set(written))
                self.assertTrue(plan.files, name)

    def test_plan_matches_existing_writers(self):
        """Der Plan schreibt dieselben Dateien wie die bisherigen Einzelfunktionen."""
        options = ExportOptions(books=True, reports=True, musician_folders=True, musician_books=True,
                                program_name="Konzert", group_by_instrument=True, musicians=list(BAND))
        ordered = [self.results[1], self.results[0], self.results[2]]
        plan = plan_export(self.results, ordered, options=options)
        with tempfile.TemporaryDirectory() as new, tempfile.TemporaryDirectory() as old:
            execute_plan(plan, self.results, new, options)
            used: set = set()
            for result in self.results:
                export_document(result, old, group_by_instrument=True, used=used)
            write_books(ordered, Path(old), "Konzert")
            write_musician_folders(ordered, BAND, Path(old), Naming(), False, "Konzert", True)
            reference = files_below(Path(old))
            produced = files_below(Path(new))
            # Berichte kennt der alte Ablauf nur über reports.py, die Dateien selbst sind unabhängig davon
            self.assertEqual(produced - {"übersicht.csv"}, reference)

    def test_written_pdfs_carry_planned_metadata_and_pages(self):
        import fitz

        options = ExportOptions(books=True, musician_folders=True, musician_books=True, program_name="Konzert",
                                musicians=list(BAND), group_by_title=True)
        plan = plan_export(self.results, options=options)
        with tempfile.TemporaryDirectory() as tmp:
            execute_plan(plan, self.results, tmp, options)
            for file in plan.files:
                with fitz.open(Path(tmp, file.path)) as document:
                    self.assertEqual(len(document), file.page_count, file.path)
                    for key, value in file.metadata.items():
                        self.assertEqual(document.metadata[key], value, f"{file.path}: {key}")

    def test_overview_file_column_lists_written_files(self):
        for fmt in ("pdf", "png"):
            options = ExportOptions(reports=True, group_by_instrument=True, export_format=fmt)
            plan = plan_export(self.results, options=options)
            with tempfile.TemporaryDirectory() as tmp:
                execute_plan(plan, self.results, tmp, options)
                with open(Path(tmp, "Übersicht.csv"), encoding="utf-8-sig") as handle:
                    rows = list(csv.reader(handle, delimiter=";"))[1:]
                listed = [name.replace("\\", "/").lower() for row in rows for name in row[10].split(", ") if name]
                parts = [f.path.as_posix().lower() for f in plan.files if f.kind == "part"]
                self.assertEqual(sorted(listed), sorted(parts))
                self.assertTrue(all(row[10] for row in rows if row[2] != "Unbekannt"))
                self.assertTrue(set(listed) <= files_below(Path(tmp)))

    def test_png_files_per_page(self):
        options = ExportOptions(export_format="png")
        plan = plan_export(self.results, options=options)
        self.assertTrue(all(f.path.suffix == ".png" and f.page_count == 1 and not f.metadata for f in plan.files))
        multi = [f for f in plan.files if " - Seite " in f.name]
        self.assertTrue(multi)  # Horn mit Folgeseite

    def test_duplicate_titles_get_numbered_names(self):
        plan = plan_export(self.results, options=ExportOptions())
        names = [f.name.lower() for f in plan.files]
        self.assertEqual(len(names), len(set(names)))
        self.assertTrue(any("(2)" in name for name in names))

    def test_reports_listed_and_csv_written(self):
        options = ExportOptions(parts=False, reports=True)
        plan = plan_export(self.results, options=options)
        self.assertEqual([f.path.name for f in plan.files], ["Übersicht.csv"])  # keine Besetzungsliste im Beispiel
        with tempfile.TemporaryDirectory() as tmp:
            execute_plan(plan, self.results, tmp, options)
            with open(Path(tmp, "Übersicht.csv"), encoding="utf-8-sig") as handle:
                rows = list(csv.reader(handle, delimiter=";"))
            self.assertGreater(len(rows), 10)

    def test_skip_copies_removes_copies_and_warns(self):
        every = plan_export(self.results, options=ExportOptions())
        skipped = plan_export(self.results, options=ExportOptions(skip_copies=True))
        self.assertLess(len(skipped.files), len(every.files))
        self.assertTrue(any("Kopie" in w for f in skipped.files for w in f.warnings))

    def test_warnings_for_unknown_and_unchecked(self):
        plan = plan_export(self.results, options=ExportOptions())
        texts = [w for f in plan.files for w in f.warnings]
        self.assertTrue(any("nicht erkannt" in t for t in texts))

    def test_missing_pairs_and_helpers(self):
        options = ExportOptions(musician_folders=True, musician_books=True, program_name="Jahr", musicians=list(BAND))
        plan = plan_export(self.results, options=options)
        missing = {(title, m.instrument) for title, m in plan.missing}
        self.assertIn(("Polka", "Flügelhorn"), missing)
        self.assertIn(("Marsch", "Trompete"), missing)
        self.assertNotIn(("Polka", "Flöte"), missing)
        by_musician = plan.by_musician()
        self.assertEqual(list(by_musician), ["Anna Berger", "Ben Moser", "Cara Huber", "Dora/Fux", "Eva Gruber"])
        self.assertEqual(by_musician["Eva Gruber"], [])
        self.assertTrue(all(f.musician == "Cara Huber" for f in by_musician["Cara Huber"]))
        self.assertTrue(any(f.kind == "musician_book" for f in by_musician["Anna Berger"]))
        folders = plan.by_folder()
        self.assertEqual(list(folders), sorted(folders, key=lambda k: (k != "", k.lower())))
        self.assertEqual(sum(len(v) for v in folders.values()), plan.count())
        self.assertEqual(plan.count("musician_book"), 4)
        self.assertTrue(all(f.folder.startswith("Musiker/") for f in plan.files if f.musician))

    def test_missing_without_folders(self):
        plan = plan_export(self.results, options=ExportOptions(parts=False), musicians=BAND)
        self.assertEqual(plan.files, [])
        self.assertTrue(plan.missing)

    def test_progress_and_error_reporting(self):
        options = ExportOptions(group_by_title=True)
        plan = plan_export(self.results, options=options)
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            written, errors = execute_plan(plan, self.results, tmp, options, lambda d, t, text: calls.append((d, t)))
            self.assertEqual((calls[0], calls[-1]), ((0, len(plan.files)), (len(plan.files), len(plan.files))))
            self.assertEqual(len(written), len(plan.files))
        # kaputte Quelle: Fehler pro Datei, der Rest läuft weiter
        broken = make_results(Path(self.source_dir), {"Kaputt": ["Tuba"]})
        broken[0].source.paths[0].unlink()
        plan = plan_export(self.results + broken, options=options)
        with tempfile.TemporaryDirectory() as tmp:
            written, errors = execute_plan(plan, self.results + broken, tmp, options)
            self.assertEqual(len(errors), 1)
            self.assertEqual(len(written), len(plan.files) - 1)


class PlanningIsLightweight(unittest.TestCase):
    def test_planning_needs_no_pdf_and_is_fast(self):
        """Planen rendert nichts und öffnet keine Datei; 100 Stücke dauern nur Sekundenbruchteile."""
        with tempfile.TemporaryDirectory() as tmp:
            base = make_results(Path(tmp))
            results = []
            for n in range(100):
                template = base[n % len(base)]
                results.append(DocumentResult(Source([Path(tmp) / f"gibt-es-nicht-{n}.pdf"], f"s{n}"), template.scans,
                                              f"Stück {n}", template.decisions, "K"))
            options = ExportOptions(books=True, reports=True, musician_folders=True, musician_books=True,
                                    group_by_title=True, group_by_instrument=True, program_name="Programm",
                                    musicians=BAND * 4)
            start = time.perf_counter()
            plan = plan_export(results, options=options)
            elapsed = time.perf_counter() - start
            print(f"\nplan_export: {len(results)} Stücke, {len(plan.files)} Dateien in {elapsed * 1000:.0f} ms")
            self.assertIsInstance(plan, ExportPlan)
            self.assertGreater(len(plan.files), 300)
            self.assertLess(elapsed, 3.0)


if __name__ == "__main__":
    unittest.main()
