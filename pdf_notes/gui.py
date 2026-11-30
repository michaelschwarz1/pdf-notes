from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from pathlib import Path
from typing import Dict, List

from .core import extract_from_pdf
from .ocr import configure_ocr

SOURCE_LABELS = {
    "kopf": "",
    "seite": " [im Seiteninhalt gefunden]",
    "folgeseite": " [Folgeseite]",
    "besetzung": "",
    "unbekannt": " [nicht erkannt]",
}
CHECKED, UNCHECKED = "☑", "☐"


def find_pdfs(folder: Path, recursive: bool) -> List[Path]:
    pattern = "**/*" if recursive else "*"
    pdfs = [p for p in folder.glob(pattern) if p.is_file() and p.suffix.lower() == ".pdf"]
    return sorted(pdfs, key=lambda p: str(p).lower())


class PdfNotesApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("PDF Notes Extractor")
        self.root.geometry("900x720")

        base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()  # .exe: daneben
        self.output_dir = tk.StringVar(value=str(base / "exports"))
        self.ocr_if_empty = tk.BooleanVar(value=True)
        self.export_format = tk.StringVar(value="pdf")
        self.custom_instruments = tk.StringVar(value="")
        self.group_by_title = tk.BooleanVar(value=True)
        self.group_by_instrument = tk.BooleanVar(value=False)
        self.skip_copies = tk.BooleanVar(value=False)
        self.recursive = tk.BooleanVar(value=False)
        self.status_text = tk.StringVar(value="Bereit")
        self.events: "queue.Queue[tuple]" = queue.Queue()
        self.checked: Dict[str, bool] = {}
        self.running = False

        self._build_ui()
        warning = configure_ocr().warning
        if warning:
            self.status_text.set(warning)

    # --- Aufbau ---------------------------------------------------------------

    def _build_ui(self) -> None:
        frame = tk.Frame(self.root, padx=16, pady=16)
        frame.pack(fill="both", expand=True)

        tk.Label(frame, text="PDF-Dateien (anklicken zum An-/Abwählen)", anchor="w").pack(fill="x")
        buttons = tk.Frame(frame)
        buttons.pack(fill="x", pady=(4, 4))
        tk.Button(buttons, text="Dateien hinzufügen…", command=self.add_files).pack(side="left")
        tk.Button(buttons, text="Ordner hinzufügen…", command=self.add_folder).pack(side="left", padx=(8, 0))
        tk.Checkbutton(buttons, text="mit Unterordnern", variable=self.recursive).pack(side="left", padx=(4, 0))
        tk.Button(buttons, text="Liste leeren", command=self.clear_files).pack(side="right")
        tk.Button(buttons, text="Keine", command=lambda: self.set_all(False)).pack(side="right", padx=(0, 8))
        tk.Button(buttons, text="Alle", command=lambda: self.set_all(True)).pack(side="right", padx=(0, 4))

        list_frame = tk.Frame(frame)
        list_frame.pack(fill="both", expand=True, pady=(0, 10))
        self.files = ttk.Treeview(list_frame, columns=("check", "name", "status"), show="headings", height=8)
        self.files.heading("check", text="")
        self.files.heading("name", text="Datei")
        self.files.heading("status", text="Status")
        self.files.column("check", width=36, stretch=False, anchor="center")
        self.files.column("name", width=480)
        self.files.column("status", width=300)
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.files.yview)
        self.files.configure(yscrollcommand=scrollbar.set)
        self.files.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="left", fill="y")
        self.files.bind("<Button-1>", self._on_click)
        self.files.bind("<space>", self._on_space)

        tk.Label(frame, text="Export-Ordner", anchor="w").pack(fill="x")
        row = tk.Frame(frame)
        row.pack(fill="x", pady=(4, 10))
        tk.Entry(row, textvariable=self.output_dir, width=70).pack(side="left", fill="x", expand=True)
        tk.Button(row, text="Ordner", command=self.choose_output_dir).pack(side="left", padx=(8, 0))

        options = tk.Frame(frame)
        options.pack(fill="x", pady=(0, 6))
        tk.Label(options, text="Export-Format").pack(side="left")
        tk.OptionMenu(options, self.export_format, "pdf", "png").pack(side="left", padx=(8, 16))
        tk.Checkbutton(options, text="Ordner pro Stück", variable=self.group_by_title).pack(side="left")
        tk.Checkbutton(options, text="Ordner pro Instrument", variable=self.group_by_instrument).pack(
            side="left", padx=(12, 0)
        )
        tk.Checkbutton(options, text="Kopien derselben Stimme nur einmal", variable=self.skip_copies).pack(
            side="left", padx=(12, 0)
        )
        tk.Checkbutton(frame, text="OCR verwenden, falls eingebetteter Text fehlt", variable=self.ocr_if_empty).pack(
            anchor="w", pady=(0, 6)
        )

        tk.Label(frame, text="Optionale Instrumente (kommagetrennt)", anchor="w").pack(fill="x")
        tk.Entry(frame, textvariable=self.custom_instruments).pack(fill="x", pady=(4, 10))

        self.start_button = tk.Button(frame, text="Ausgewählte verarbeiten", command=self.process, width=24)
        self.start_button.pack(anchor="w", pady=(4, 8))

        tk.Label(frame, textvariable=self.status_text, anchor="w", fg="blue").pack(fill="x")
        self.log = tk.Text(frame, height=12, wrap="none")
        self.log.pack(fill="both", expand=True, pady=(6, 0))

    # --- Dateiliste -------------------------------------------------------------

    def _add_paths(self, paths: List[Path]) -> int:
        added = 0
        for path in paths:
            key = str(path.resolve())
            if key in self.checked:
                continue
            self.checked[key] = True
            self.files.insert("", "end", iid=key, values=(CHECKED, str(path), ""))
            added += 1
        return added

    def add_files(self) -> None:
        selected = filedialog.askopenfilenames(filetypes=[("PDF-Dateien", "*.pdf")])
        self._add_paths([Path(p) for p in selected])

    def add_folder(self) -> None:
        selected = filedialog.askdirectory()
        if not selected:
            return
        pdfs = find_pdfs(Path(selected), self.recursive.get())
        added = self._add_paths(pdfs)
        self.status_text.set(f"{added} PDF-Dateien aus {selected} hinzugefügt")

    def clear_files(self) -> None:
        if self.running:
            return
        self.files.delete(*self.files.get_children())
        self.checked.clear()

    def set_all(self, value: bool) -> None:
        for key in self.checked:
            self._set_checked(key, value)

    def _set_checked(self, key: str, value: bool) -> None:
        if self.running:
            return
        self.checked[key] = value
        self.files.set(key, "check", CHECKED if value else UNCHECKED)

    def _on_click(self, event) -> None:
        if self.files.identify_region(event.x, event.y) != "cell":
            return
        key = self.files.identify_row(event.y)
        if key:
            self._set_checked(key, not self.checked[key])

    def _on_space(self, _event) -> None:
        for key in self.files.selection():
            self._set_checked(key, not self.checked[key])

    def choose_output_dir(self) -> None:
        selected = filedialog.askdirectory()
        if selected:
            self.output_dir.set(selected)

    # --- Verarbeitung -----------------------------------------------------------

    def process(self) -> None:
        selected = [key for key in self.files.get_children() if self.checked.get(key)]
        if not selected:
            messagebox.showwarning("Hinweis", "Bitte mindestens eine PDF-Datei hinzufügen und auswählen.")
            return

        output_dir = Path(self.output_dir.get())
        options = dict(
            ocr_if_empty=self.ocr_if_empty.get(),
            export_dir=output_dir,
            export_format=self.export_format.get(),
            custom_instruments=[v.strip() for v in self.custom_instruments.get().split(",") if v.strip()],
            group_by_title=self.group_by_title.get(),
            group_by_instrument=self.group_by_instrument.get(),
            skip_copies=self.skip_copies.get(),
        )
        self.running = True
        self.start_button.config(state="disabled")
        self.log.delete("1.0", tk.END)
        for key in selected:
            self.files.set(key, "status", "wartet")

        def work() -> None:
            for number, key in enumerate(selected, start=1):
                self.events.put(("start", key, number, len(selected)))
                progress = lambda done, total, step, key=key: self.events.put(("progress", key, f"{step} {done}/{total}"))
                try:
                    self.events.put(("file_done", key, extract_from_pdf(key, progress=progress, **options)))
                except Exception as exc:  # pragma: no cover - UI path
                    self.events.put(("file_error", key, exc))
            self.events.put(("all_done", output_dir))

        threading.Thread(target=work, daemon=True).start()
        self.root.after(100, self._poll_events)

    def _poll_events(self) -> None:
        """Tk darf nur im Hauptthread angefasst werden, daher kommen Ergebnisse über eine Queue."""
        while not self.events.empty():
            kind, *data = self.events.get()
            if kind == "start":
                key, number, total = data
                self.status_text.set(f"Datei {number}/{total}: {Path(key).name}")
                self.files.set(key, "status", "läuft…")
                self.files.see(key)
            elif kind == "progress":
                self.files.set(data[0], "status", data[1])
            elif kind == "file_done":
                self._show_results(*data)
            elif kind == "file_error":
                key, exc = data
                self.files.set(key, "status", f"Fehler: {exc}")
                self.log.insert(tk.END, f"== {Path(key).name}\n   FEHLER: {exc}\n\n")
            elif kind == "all_done":
                self._finish(data[0])
                return
        self.root.after(100, self._poll_events)

    def _show_results(self, key: str, analyses) -> None:
        review = [a for a in analyses if a.needs_review]
        parts = [a for a in analyses if a.source != "folgeseite" and a.copy_number == 1]
        status = f"fertig: {len(parts)} Stimmen"
        if review:
            status += f", ⚠ {len(review)} prüfen"
        self.files.set(key, "status", status)

        title = analyses[0].title if analyses else "?"
        self.log.insert(tk.END, f"== {Path(key).name}  →  {title}\n")
        for analysis in analyses:
            marker = "⚠ " if analysis.needs_review else "   "
            copy = " [Kopie]" if analysis.copy_number > 1 else ""
            self.log.insert(
                tk.END,
                f"{marker}Seite {analysis.page_number:>3}: {analysis.output_name}"
                f"{SOURCE_LABELS.get(analysis.source, '')}{copy}  ({analysis.confidence:.0%})\n",
            )
        self.log.insert(tk.END, "\n")
        self.log.see(tk.END)

    def _finish(self, output_dir: Path) -> None:
        self.running = False
        self.start_button.config(state="normal")
        statuses = [self.files.set(key, "status") for key in self.files.get_children() if self.checked.get(key)]
        errors = sum(s.startswith("Fehler") for s in statuses)
        warnings = sum("⚠" in s for s in statuses)
        summary = f"Fertig: {len(statuses) - errors} von {len(statuses)} Dateien verarbeitet"
        if warnings:
            summary += f", {warnings} mit Seiten zur Prüfung"
        if errors:
            summary += f", {errors} mit Fehler"
        self.status_text.set(summary)
        messagebox.showinfo("Fertig", f"{summary}.\nExport nach {output_dir}")


def main() -> None:
    root = tk.Tk()
    PdfNotesApp(root)
    root.mainloop()
