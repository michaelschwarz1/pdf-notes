from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from pathlib import Path
from typing import Callable, Dict, List

from .cache import OcrCache
from .core import DocumentResult, analyze_source, register_instrument
from .memory import CorrectionMemory
from .ocr import configure_ocr
from .band_tab import BandPanel
from .export_tab import ExportPanel
from .review import ReviewPanel
from .settings import Settings, cache_dir, config_dir, load_settings, save_settings
from .sources import IMAGE_EXTENSIONS, Source, find_inputs, group_sources

CHECKED, UNCHECKED = "☑", "☐"


FILE_TYPES = [
    ("PDF und Bilder", " ".join(f"*{ext}" for ext in [".pdf", *sorted(IMAGE_EXTENSIONS)])),
    ("PDF-Dateien", "*.pdf"),
    ("Bilder", " ".join(f"*{ext}" for ext in sorted(IMAGE_EXTENSIONS))),
]


def find_pdfs(folder: Path, recursive: bool) -> List[Path]:
    pattern = "**/*" if recursive else "*"
    pdfs = [p for p in folder.glob(pattern) if p.is_file() and p.suffix.lower() == ".pdf"]
    return sorted(pdfs, key=lambda p: str(p).lower())


def default_output_dir() -> Path:
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()  # .exe: daneben
    return base / "exports"


class PdfNotesApp:
    def __init__(self, root: tk.Tk, settings: Settings | None = None, memory: CorrectionMemory | None = None) -> None:
        self.root = root
        self.root.title("PDF Notes Extractor")
        self.root.geometry("1150x800")
        self.settings = settings if settings is not None else load_settings()
        s = self.settings

        self.output_dir = tk.StringVar(value=s.output_dir or str(default_output_dir()))
        self.export_format = tk.StringVar(value=s.export_format)
        self.group_by_title = tk.BooleanVar(value=s.group_by_title)
        self.group_by_instrument = tk.BooleanVar(value=s.group_by_instrument)
        self.skip_copies = tk.BooleanVar(value=s.skip_copies)
        self.recursive = tk.BooleanVar(value=s.recursive)
        self.ocr_if_empty = tk.BooleanVar(value=s.ocr_if_empty)
        self.use_cache = tk.BooleanVar(value=s.use_cache)
        self.correct_photos = tk.BooleanVar(value=s.correct_photos)
        self.full_pages = tk.BooleanVar(value=s.full_pages)
        self.custom_instruments = tk.StringVar(value=s.custom_instruments)
        self.status_text = tk.StringVar(value="Bereit")

        self.memory = memory if memory is not None else CorrectionMemory(config_dir() / "corrections.json")
        self.memory.register_aliases()  # gelernte Schreibweisen gelten sofort
        self.events: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self.checked: Dict[str, bool] = {}
        self.sources: Dict[str, Source] = {}
        self.busy = False

        self.notebook = ttk.Notebook(root)
        self.notebook.pack(fill="both", expand=True)
        files_tab = tk.Frame(self.notebook, padx=12, pady=12)
        review_tab = tk.Frame(self.notebook)
        export_tab = tk.Frame(self.notebook)
        band_tab = tk.Frame(self.notebook)
        self.notebook.add(files_tab, text="1. Dateien & Analyse")
        self.notebook.add(review_tab, text="2. Prüfen")
        self.notebook.add(export_tab, text="3. Export")
        self.notebook.add(band_tab, text="4. Besetzung")
        self._build_files_tab(files_tab)
        self.review = ReviewPanel(review_tab, self)
        self.exporter = ExportPanel(export_tab, self)
        self.band = BandPanel(band_tab, self)
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        warning = configure_ocr().warning
        if warning:
            self.status_text.set(warning)
        self._poll_events()

    # --- Reiter 1: Dateien ------------------------------------------------------

    def _build_files_tab(self, frame: tk.Frame) -> None:
        tk.Label(frame, text="Stücke: PDFs oder Bilder – Bilder im selben Ordner ergeben ein Stück "
                              "(anklicken zum An-/Abwählen)", anchor="w").pack(fill="x")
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
        self.files = ttk.Treeview(list_frame, columns=("check", "name", "status"), show="headings", height=12)
        self.files.heading("check", text="")
        self.files.heading("name", text="Datei bzw. Bilderordner")
        self.files.heading("status", text="Status")
        self.files.column("check", width=36, stretch=False, anchor="center")
        self.files.column("name", width=600)
        self.files.column("status", width=320)
        scrollbar = ttk.Scrollbar(list_frame, orient="vertical", command=self.files.yview)
        self.files.configure(yscrollcommand=scrollbar.set)
        self.files.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="left", fill="y")
        self.files.bind("<Button-1>", self._on_click)
        self.files.bind("<space>", self._on_space)

        options = tk.LabelFrame(frame, text="Analyse", padx=8, pady=6)
        options.pack(fill="x")
        tk.Checkbutton(options, text="OCR verwenden, falls eingebetteter Text fehlt",
                       variable=self.ocr_if_empty).pack(anchor="w")
        tk.Checkbutton(options, text="Zwischenspeicher nutzen (bereits gelesene Dateien öffnen sofort)",
                       variable=self.use_cache).pack(anchor="w")
        tk.Checkbutton(options, text="Fotos entzerren (Blatt im Foto finden, Perspektive und Schräglage korrigieren)",
                       variable=self.correct_photos).pack(anchor="w")
        tk.Label(options, text="Eigene Instrumente (kommagetrennt)", anchor="w").pack(fill="x", pady=(6, 0))
        tk.Entry(options, textvariable=self.custom_instruments).pack(fill="x", pady=(2, 0))

        extra = tk.LabelFrame(frame, text="Erweiterte Erkennung (langsamer)", padx=8, pady=6)
        extra.pack(fill="x", pady=(8, 0))
        tk.Checkbutton(extra, text="Ganze Seiten lesen – findet auch zwei Stimmen untereinander auf einer Seite "
                                   "(etwa doppelte Analysezeit)", variable=self.full_pages).pack(anchor="w")

        self.analyze_button = tk.Button(frame, text="Ausgewählte analysieren", command=self.analyze, width=26)
        self.analyze_button.pack(anchor="w", pady=(10, 6))
        tk.Label(frame, textvariable=self.status_text, anchor="w", fg="blue").pack(fill="x")

    def _add_paths(self, paths: List[Path]) -> int:
        """Pfade gruppieren (Bilder je Ordner zu einem Stück) und hinzufügen."""
        return self._add_sources(group_sources(paths))

    def _add_sources(self, sources: List[Source]) -> int:
        added = 0
        for source in sources:
            key = source.key
            if key in self.checked:
                continue
            self.checked[key] = True
            self.sources[key] = source
            self.files.insert("", "end", iid=key, values=(CHECKED, source.display, ""))
            added += 1
        return added

    def add_files(self) -> None:
        selected = filedialog.askopenfilenames(filetypes=FILE_TYPES, initialdir=self.settings.last_input_dir or None)
        if selected:
            self.settings.last_input_dir = str(Path(selected[0]).parent)
        self._add_paths([Path(p) for p in selected])

    def add_folder(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.settings.last_input_dir or None)
        if not selected:
            return
        self.settings.last_input_dir = selected
        added = self._add_sources(find_inputs(Path(selected), self.recursive.get()))
        self.status_text.set(f"{added} Stücke aus {selected} hinzugefügt")

    def clear_files(self) -> None:
        if self.busy:
            return
        self.files.delete(*self.files.get_children())
        self.checked.clear()
        self.sources.clear()

    def set_all(self, value: bool) -> None:
        for key in self.checked:
            self._set_checked(key, value)

    def _set_checked(self, key: str, value: bool) -> None:
        if self.busy:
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
        selected = filedialog.askdirectory(initialdir=self.output_dir.get() or None)
        if selected:
            self.output_dir.set(selected)

    # --- Hintergrundarbeit ------------------------------------------------------

    def post(self, callback: Callable[[], None]) -> None:
        """Aus einem Hintergrund-Thread: ``callback`` im Tk-Hauptthread ausführen."""
        self.events.put(callback)

    def _poll_events(self) -> None:
        while not self.events.empty():
            self.events.get()()
        self.root.after(100, self._poll_events)

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        self.analyze_button.config(state=state)
        self.exporter.export_button.config(state=state)
        if not busy:
            self.review.show_preview()

    # --- Analyse ----------------------------------------------------------------

    def analyze(self) -> None:
        selected = [key for key in self.files.get_children() if self.checked.get(key)]
        if not selected:
            messagebox.showwarning("Hinweis", "Bitte mindestens eine PDF-Datei hinzufügen und auswählen.")
            return
        for name in self.custom_instruments.get().split(","):
            register_instrument(name)
        use_ocr, cache = self.ocr_if_empty.get(), OcrCache(cache_dir()) if self.use_cache.get() else None
        for key in selected:
            self.sources[key].correct_photos = self.correct_photos.get()
        memory = self.memory.snapshot()  # der Thread liest eine Kopie, die Oberfläche schreibt weiter
        full_pages = self.full_pages.get()
        self.save_settings()
        self.set_busy(True)
        for key in selected:
            self.files.set(key, "status", "wartet")

        def status(key: str, text: str) -> None:
            self.post(lambda: self.files.set(key, "status", text))

        def work() -> None:
            results: List[DocumentResult] = []
            for number, key in enumerate(selected, start=1):
                source = self.sources[key]
                self.post(lambda n=number, s=source: self.status_text.set(f"Stück {n}/{len(selected)}: {s.name}"))
                try:
                    result = analyze_source(source, use_ocr=use_ocr, cache=cache, full_pages=full_pages,
                                            progress=lambda done, total, step, k=key: status(k, f"{step} {done}/{total}"))
                except Exception as exc:  # pragma: no cover - UI path
                    status(key, f"Fehler: {exc}")
                    continue
                restored = memory.apply(result)
                results.append(result)
                analyses, parts = result.assemble()
                review = sum(a.needs_review for a in analyses)
                status(key, f"{result.title}: {len(parts)} Stimmen" + (f", ⚠ {review} prüfen" if review else "")
                       + (f", {restored} Korrekturen übernommen" if restored else ""))
            self.post(lambda: self._analysis_done(results))

        threading.Thread(target=work, daemon=True).start()

    def _analysis_done(self, results: List[DocumentResult]) -> None:
        self.set_busy(False)
        if not results:
            self.status_text.set("Keine Datei konnte analysiert werden.")
            return
        self.status_text.set(f"Analyse fertig: {len(results)} Stücke. Weiter im Reiter „Prüfen“.")
        self.review.load(results)
        self.exporter.load()
        self.notebook.select(1)

    def _on_tab_changed(self, _event=None) -> None:
        if self.notebook.index("current") == 2:  # Export: Prüfbericht nach Korrekturen aktualisieren
            self.exporter.refresh()

    # --- Einstellungen ----------------------------------------------------------

    def save_settings(self) -> None:
        s = self.settings
        s.output_dir = self.output_dir.get()
        s.export_format = self.export_format.get()
        s.group_by_title = self.group_by_title.get()
        s.group_by_instrument = self.group_by_instrument.get()
        s.skip_copies = self.skip_copies.get()
        s.recursive = self.recursive.get()
        s.ocr_if_empty = self.ocr_if_empty.get()
        s.use_cache = self.use_cache.get()
        s.correct_photos = self.correct_photos.get()
        s.full_pages = self.full_pages.get()
        s.custom_instruments = self.custom_instruments.get()
        e = self.exporter
        s.export_parts, s.naming_template = e.export_parts.get(), e.template.get()
        s.naming_language, s.tuning_style = e.language.get(), e.tuning_style.get()
        s.metadata, s.optimize, s.write_reports = e.metadata.get(), e.optimize.get(), e.write_reports.get()
        s.books, s.program_name = e.books.get(), e.program_name.get()
        s.musician_folders, s.musician_books = e.musician_folders.get(), e.musician_books.get()
        try:
            save_settings(s)
        except OSError:  # pragma: no cover - z. B. schreibgeschütztes Profil
            pass

    def on_close(self) -> None:
        self.save_settings()
        self.review.close_documents()
        self.root.destroy()


def main() -> None:
    root = tk.Tk()
    PdfNotesApp(root)
    root.mainloop()
