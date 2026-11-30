"""Reiter "Export": Ziel, Dateinamen, Aufbereitung, Programm (Mappen, Musiker) und Prüfbericht."""

from __future__ import annotations

import os
import threading
import tkinter as tk
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from pathlib import Path
from typing import TYPE_CHECKING, List

from .export import export_document
from .naming import TEMPLATE_EXAMPLES, Naming, part_filename, unknown_fields
from .program import Musician, band_check, write_books, write_musician_folders
from .reports import check_roster, write_overview, write_roster_report

if TYPE_CHECKING:  # pragma: no cover
    from .core import DocumentResult
    from .gui import PdfNotesApp


class ExportPanel:
    def __init__(self, parent: tk.Widget, app: "PdfNotesApp") -> None:
        self.app = app
        self.order: List[int] = []  # Programmreihenfolge als Indizes in app.review.results
        s = app.settings
        self.export_parts = tk.BooleanVar(value=s.export_parts)
        self.template = tk.StringVar(value=s.naming_template)
        self.language = tk.StringVar(value=s.naming_language)
        self.tuning_style = tk.StringVar(value=s.tuning_style)
        self.metadata = tk.BooleanVar(value=s.metadata)
        self.optimize = tk.BooleanVar(value=s.optimize)
        self.write_reports = tk.BooleanVar(value=s.write_reports)
        self.books = tk.BooleanVar(value=s.books)
        self.program_name = tk.StringVar(value=s.program_name)
        self.musician_folders = tk.BooleanVar(value=s.musician_folders)
        self.musician_books = tk.BooleanVar(value=s.musician_books)
        self.example = tk.StringVar()
        self._build(parent)
        for var in (self.template, self.language, self.tuning_style):
            var.trace_add("write", lambda *_: self.update_example())

    # --- Aufbau ---------------------------------------------------------------

    def _build(self, parent: tk.Widget) -> None:
        app = self.app
        left = tk.Frame(parent, padx=8, pady=8)
        left.pack(side="left", fill="both", expand=True)
        right = tk.Frame(parent, padx=8, pady=8)
        right.pack(side="left", fill="both", expand=True)

        target = tk.LabelFrame(left, text="Ziel", padx=8, pady=6)
        target.pack(fill="x")
        row = tk.Frame(target)
        row.pack(fill="x")
        tk.Label(row, text="Export-Ordner").pack(side="left")
        tk.Entry(row, textvariable=app.output_dir).pack(side="left", fill="x", expand=True, padx=6)
        tk.Button(row, text="Ordner", command=app.choose_output_dir).pack(side="left")
        row = tk.Frame(target)
        row.pack(fill="x", pady=(6, 0))
        tk.Checkbutton(row, text="Einzelstimmen", variable=self.export_parts).pack(side="left")
        tk.Label(row, text="Format").pack(side="left", padx=(12, 0))
        tk.OptionMenu(row, app.export_format, "pdf", "png").pack(side="left", padx=(4, 12))
        tk.Checkbutton(row, text="Ordner pro Stück", variable=app.group_by_title).pack(side="left")
        tk.Checkbutton(row, text="Ordner pro Instrument", variable=app.group_by_instrument).pack(side="left", padx=8)
        tk.Checkbutton(target, text="Kopien derselben Stimme nur einmal", variable=app.skip_copies).pack(anchor="w")

        names = tk.LabelFrame(left, text="Dateinamen", padx=8, pady=6)
        names.pack(fill="x", pady=(8, 0))
        row = tk.Frame(names)
        row.pack(fill="x")
        tk.Label(row, text="Vorlage").pack(side="left")
        ttk.Combobox(row, textvariable=self.template, values=TEMPLATE_EXAMPLES).pack(side="left", fill="x",
                                                                                    expand=True, padx=6)
        tk.Label(names, text="Platzhalter: {Titel} {Instrument} {Instrumentname} {Stimmung} {Stimme} "
                             "{Schlüssel} {Komponist}", fg="#555555", anchor="w").pack(fill="x")
        row = tk.Frame(names)
        row.pack(fill="x", pady=(4, 0))
        tk.Label(row, text="Sprache").pack(side="left")
        tk.Radiobutton(row, text="Deutsch", value="de", variable=self.language).pack(side="left")
        tk.Radiobutton(row, text="Englisch", value="en", variable=self.language).pack(side="left")
        tk.Label(row, text="Stimmung").pack(side="left", padx=(16, 0))
        tk.Radiobutton(row, text="B / Es", value="de", variable=self.tuning_style).pack(side="left")
        tk.Radiobutton(row, text="Bb / Eb", value="en", variable=self.tuning_style).pack(side="left")
        tk.Label(names, textvariable=self.example, fg="blue", anchor="w").pack(fill="x", pady=(4, 0))

        output = tk.LabelFrame(left, text="Aufbereitung", padx=8, pady=6)
        output.pack(fill="x", pady=(8, 0))
        tk.Checkbutton(output, text="Titel, Komponist und Stimme in die PDF schreiben (Notenapps zeigen sie an)",
                       variable=self.metadata).pack(anchor="w")
        tk.Checkbutton(output, text="Für Tablets optimieren: Schwarzweiß, Licht ausgleichen, Ränder abschneiden "
                                    "(viel kleinere Dateien)", variable=self.optimize).pack(anchor="w")
        tk.Checkbutton(output, text="Übersicht und Vollständigkeit als CSV (für Excel) ablegen",
                       variable=self.write_reports).pack(anchor="w")

        program = tk.LabelFrame(left, text="Programm", padx=8, pady=6)
        program.pack(fill="both", expand=True, pady=(8, 0))
        row = tk.Frame(program)
        row.pack(fill="x")
        tk.Label(row, text="Name").pack(side="left")
        tk.Entry(row, textvariable=self.program_name).pack(side="left", fill="x", expand=True, padx=6)
        tk.Checkbutton(program, text="Mappe pro Stimme: alle Stücke in Programmreihenfolge in einer PDF",
                       variable=self.books).pack(anchor="w")
        tk.Checkbutton(program, text="Ordner pro Musiker laut Besetzung (Reiter 4)",
                       variable=self.musician_folders).pack(anchor="w")
        tk.Checkbutton(program, text="    … mit persönlicher Mappe", variable=self.musician_books).pack(anchor="w")
        tk.Label(program, text="Reihenfolge der Stücke", anchor="w").pack(fill="x", pady=(6, 0))
        order_row = tk.Frame(program)
        order_row.pack(fill="both", expand=True)
        self.order_list = tk.Listbox(order_row, height=7, activestyle="none")
        self.order_list.pack(side="left", fill="both", expand=True)
        buttons = tk.Frame(order_row)
        buttons.pack(side="left", padx=(6, 0))
        tk.Button(buttons, text="↑", width=3, command=lambda: self.move(-1)).pack()
        tk.Button(buttons, text="↓", width=3, command=lambda: self.move(1)).pack(pady=(4, 0))

        report = tk.LabelFrame(right, text="Prüfbericht", padx=8, pady=6)
        report.pack(fill="both", expand=True)
        self.report = tk.Text(report, wrap="word", height=20, background="#f6f6f6", relief="flat")
        self.report.pack(fill="both", expand=True)
        row = tk.Frame(right)
        row.pack(fill="x", pady=(8, 0))
        tk.Button(row, text="Bericht aktualisieren", command=self.refresh_report).pack(side="left")
        self.export_button = tk.Button(row, text="Exportieren", width=18, command=self.export)
        self.export_button.pack(side="right")

    # --- Inhalte ----------------------------------------------------------------

    @property
    def results(self) -> List["DocumentResult"]:
        return self.app.review.results

    def ordered_results(self) -> List["DocumentResult"]:
        return [self.results[i] for i in self.order]

    def naming(self) -> Naming:
        return Naming(self.template.get().strip() or TEMPLATE_EXAMPLES[0], self.language.get(), self.tuning_style.get())

    def load(self) -> None:
        """Nach einer Analyse: Reihenfolge wie in der Dateiliste, Programmname vorschlagen."""
        self.order = list(range(len(self.results)))
        if self.results and not self.program_name.get():
            first = self.results[0].path
            self.program_name.set(first.parent.name if not self.results[0].source.is_images else first.name)
        self.refresh()

    def refresh(self) -> None:
        self.order_list.delete(0, tk.END)
        for position, index in enumerate(self.order, start=1):
            self.order_list.insert(tk.END, f"{position}. {self.results[index].title}")
        self.update_example()
        self.refresh_report()

    def move(self, step: int) -> None:
        selection = self.order_list.curselection()
        if not selection:
            return
        position = selection[0]
        target = position + step
        if 0 <= target < len(self.order):
            self.order[position], self.order[target] = self.order[target], self.order[position]
            self.refresh()
            self.order_list.selection_set(target)

    def update_example(self) -> None:
        unknown = unknown_fields(self.template.get())
        if unknown:
            self.example.set("Unbekannter Platzhalter: " + ", ".join("{" + u + "}" for u in unknown))
            return
        for result in self.results:
            _, parts = result.assemble()
            part = next((p for p in parts if p.label is not None), None)
            if part is not None:
                self.example.set("Beispiel: " + part_filename(result.title, part, self.naming(), result.composer) + ".pdf")
                return
        self.example.set("Beispiel erscheint nach der Analyse.")

    def musicians(self) -> List[Musician]:
        return self.app.band.musicians()

    def report_lines(self) -> List[str]:
        if not self.results:
            return ["Noch keine Analyse."]
        lines: List[str] = []
        open_reviews = self.app.review.review_count()
        lines.append(f"⚠ {open_reviews} Seiten sind noch zu prüfen (Reiter 2)." if open_reviews
                     else "✓ Alle Seiten sind zugeordnet.")
        lines.append("")
        lines.append("Abgleich mit der Besetzungsliste im PDF:")
        any_roster = False
        for result in self.ordered_results():
            checks = check_roster(result)
            if not checks:
                continue
            any_roster = True
            problems = [c for c in checks if not c.ok]
            if problems:
                for check in problems:
                    lines.append(f"  {result.title}: {check.entry.count} x {check.entry.text} – {check.status}")
            else:
                lines.append(f"  {result.title}: ✓ vollständig ({len(checks)} Positionen)")
        if not any_roster:
            lines.append("  (Keines der Stücke enthält eine Besetzungsliste.)")
        lines.append("")
        musicians = self.musicians()
        lines.append("Abgleich mit der Besetzung (Reiter 4):")
        if not musicians:
            lines.append("  (Keine Besetzung eingetragen.)")
        else:
            missing = band_check(self.ordered_results(), musicians)
            for title, musician in missing:
                lines.append(f"  {title}: keine Stimme für {musician.name} ({musician.spec.display()})")
            if not missing:
                lines.append(f"  ✓ Alle {len(musicians)} Einträge haben in jedem Stück eine Stimme.")
        return lines

    def refresh_report(self) -> None:
        self.report.configure(state="normal")
        self.report.delete("1.0", tk.END)
        self.report.insert("1.0", "\n".join(self.report_lines()))
        self.report.configure(state="disabled")

    # --- Export -----------------------------------------------------------------

    def export(self) -> None:
        app = self.app
        if not self.results:
            messagebox.showinfo("Hinweis", "Bitte zuerst Dateien analysieren.")
            return
        unknown = unknown_fields(self.template.get())
        if unknown:
            messagebox.showwarning("Dateinamen", "Die Vorlage enthält unbekannte Platzhalter: " + ", ".join(unknown))
            return
        musicians = self.musicians()
        if not (self.export_parts.get() or self.books.get() or (self.musician_folders.get() and musicians)):
            messagebox.showinfo("Hinweis", "Bitte Einzelstimmen, Mappen oder Musikerordner auswählen.")
            return
        open_reviews = app.review.review_count()
        if open_reviews and not messagebox.askyesno(
            "Noch nicht alles geprüft",
            f"{open_reviews} Seiten sind noch mit ⚠ markiert und werden so exportiert, wie sie erkannt wurden.\n\n"
            "Trotzdem exportieren?",
        ):
            return
        output_dir = Path(app.output_dir.get())
        naming, ordered, program = self.naming(), self.ordered_results(), self.program_name.get().strip() or "Programm"
        part_options = dict(
            export_format=app.export_format.get(), group_by_title=app.group_by_title.get(),
            group_by_instrument=app.group_by_instrument.get(), skip_copies=app.skip_copies.get(),
            naming=naming, metadata=self.metadata.get(), optimize=self.optimize.get(),
        )
        # Alle Werte jetzt lesen: Tkinter-Variablen dürfen nur im Hauptthread angefasst werden.
        flags = dict(parts=self.export_parts.get(), reports=self.write_reports.get(), books=self.books.get(),
                     musicians=self.musician_folders.get() and bool(musicians), musician_books=self.musician_books.get(),
                     optimize=self.optimize.get())
        results = list(self.results)
        app.save_settings()
        app.set_busy(True)
        app.status_text.set("Exportiere …")

        def work() -> None:
            summary, errors, exported = [], [], []
            if flags["parts"]:
                used: set = set()
                for result in results:
                    try:
                        exported += export_document(result, output_dir, used=used, **part_options)
                    except Exception as exc:  # pragma: no cover - UI path
                        errors.append(f"{result.name}: {exc}")
                summary.append(f"{len(exported)} Einzelstimmen")
            try:
                if flags["reports"]:
                    write_overview(results, output_dir / "Übersicht.csv", naming, exported)
                    if any(check_roster(r) for r in results):
                        write_roster_report(results, output_dir / "Vollständigkeit.csv")
                    summary.append("Übersicht (CSV)")
                if flags["books"]:
                    books = write_books(ordered, output_dir, program, naming, flags["optimize"])
                    summary.append(f"{sum(1 for b in books if b.included)} Mappen")
                if flags["musicians"]:
                    write_musician_folders(ordered, musicians, output_dir, naming, flags["optimize"], program,
                                           flags["musician_books"])
                    summary.append(f"Ordner für {len({m.name for m in musicians})} Musiker")
            except Exception as exc:  # pragma: no cover - UI path
                errors.append(str(exc))
            app.post(lambda: self._done(output_dir, summary, errors))

        threading.Thread(target=work, daemon=True).start()

    def _done(self, output_dir: Path, summary: List[str], errors: List[str]) -> None:
        app = self.app
        app.set_busy(False)
        app.status_text.set("Export fertig")
        message = "Exportiert: " + ", ".join(summary) + f"\nnach {output_dir}"
        if errors:
            messagebox.showerror("Export mit Fehlern", message + "\n\nFehler:\n" + "\n".join(errors))
        elif hasattr(os, "startfile") and messagebox.askyesno("Export fertig", message + "\n\nOrdner öffnen?"):
            os.startfile(output_dir)  # type: ignore[attr-defined]
