"""Einstellungen-Panel (Seitenpanel): Erkennung, Darstellung. Gilt für alle Durchläufe."""

from __future__ import annotations

import tkinter as tk
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from typing import TYPE_CHECKING

from . import design, instruments
from .settings import Settings, cache_dir

if TYPE_CHECKING:  # pragma: no cover
    from .gui import PdfNotesApp

INDENT = 24  # Einrückung der Erklärtexte unter Häkchen


class SettingsPanel:
    def __init__(self, parent: tk.Misc, app: "PdfNotesApp") -> None:
        self.app = app
        drawer, self.footer, subtitle = app.make_drawer("Einstellungen")
        subtitle.set("gelten für alle Durchläufe")
        self._save_job = None
        self.cache_text = tk.StringVar()

        ttk.Button(self.footer, text="Auf Standard zurücksetzen", style="Link.TButton", width=0,
                   command=self.reset).pack(side="left")
        content = self._scrollable(drawer)
        self._build(content)
        for var in (app.ocr_if_empty, app.correct_photos, app.use_cache, app.custom_instruments,
                    app.exporter.template, app.exporter.language, app.exporter.tuning_style, app.theme_mode):
            var.trace_add("write", lambda *_: self._save_later())
        self.refresh_cache()
        drawer.bind("<Map>", lambda _e: self.refresh_cache(), add="+")

    # --- Gerüst ---------------------------------------------------------------------

    def _scrollable(self, drawer: ttk.Frame) -> ttk.Frame:
        """Scrollbarer Bereich im Drawer-Inhalt; gibt den inneren Rahmen zurück."""
        drawer.configure(padding=(20, 16, 12, 16))
        self.canvas = tk.Canvas(drawer, highlightthickness=0, borderwidth=0)
        design.register(self.canvas, background="bg")
        self.scrollbar = ttk.Scrollbar(drawer, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        inner = ttk.Frame(self.canvas, style="Drawer.TFrame")
        self._window = self.canvas.create_window(0, 0, window=inner, anchor="nw")
        self._inner = inner
        inner.bind("<Configure>", lambda _e: self._update_scroll())
        self.canvas.bind("<Configure>", self._on_canvas)
        drawer.winfo_toplevel().bind_all("<MouseWheel>", self._on_wheel, add="+")
        return inner

    def _on_canvas(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=max(1, event.width - 8))
        self._update_scroll()

    def _update_scroll(self) -> None:
        height = self._inner.winfo_reqheight()
        self.canvas.configure(scrollregion=(0, 0, 0, height))
        needed = height > self.canvas.winfo_height() > 1
        if needed and not self.scrollbar.winfo_ismapped():
            self.scrollbar.pack(side="right", fill="y", padx=(4, 0), before=self.canvas)
        elif not needed and self.scrollbar.winfo_ismapped():
            self.scrollbar.pack_forget()
            self.canvas.yview_moveto(0)

    def _on_wheel(self, event) -> None:
        if not self.scrollbar.winfo_ismapped() or not self.canvas.winfo_viewable():
            return
        widget = self.canvas.winfo_containing(event.x_root, event.y_root)
        while widget is not None and widget is not self.canvas:
            widget = widget.master
        if widget is self.canvas:
            self.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")

    # --- Inhalt ---------------------------------------------------------------------

    def _build(self, parent: ttk.Frame) -> None:
        app = self.app

        # Erkennung
        outer, box = design.card(parent, "Erkennung")
        outer.pack(fill="x")
        self._option(box, "Texterkennung, wenn das PDF keinen Text enthält", "Für Scans und Fotos nötig",
                     app.ocr_if_empty)
        self._option(box, "Fotos entzerren", "Blatt finden, Perspektive und Schräglage korrigieren",
                     app.correct_photos)
        self._option(box, "Bereits gelesene Dateien sofort öffnen", None, app.use_cache)
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x", padx=(INDENT, 0), pady=(0, 10))
        ttk.Label(row, textvariable=self.cache_text, style="Card.Small.TLabel").pack(side="left")
        ttk.Button(row, text="leeren", style="Card.Link.TButton", width=0, command=self.clear_cache).pack(side="left",
                                                                                                  padx=(6, 0))
        ttk.Label(box, text="Eigene Instrumente (kommagetrennt)", style="Card.Small.TLabel").pack(anchor="w",
                                                                                                    pady=(2, 3))
        ttk.Entry(box, textvariable=app.custom_instruments).pack(fill="x")

        self._build_renames(parent)

        # Darstellung
        outer, box = design.card(parent, "Darstellung")
        outer.pack(fill="x", pady=(14, 0))
        line = ttk.Frame(box, style="Card.TFrame")
        line.pack(fill="x")
        for text, value in (("Wie Windows", "system"), ("Hell", "light"), ("Dunkel", "dark")):
            ttk.Radiobutton(line, text=text, value=value, variable=app.theme_mode,
                            style="Card.TRadiobutton").pack(side="left", padx=(0, 18))

    def _build_renames(self, parent: ttk.Frame) -> None:
        """Karte „Instrumente umbenennen“: Liste der Umbenennungen und eine Zeile zum Hinzufügen."""
        outer, box = design.card(parent, "Instrumente umbenennen")
        outer.pack(fill="x", pady=(14, 0))
        ttk.Label(box, text="Erkannte Stimmen bekommen euren Namen – in Prüfansicht, Dateinamen, Ordnern und "
                            "der Besetzung. Gilt ab der nächsten Analyse.",
                  style="Card.Small.TLabel", wraplength=480, justify="left").pack(anchor="w", pady=(0, 8))
        self.rename_list = ttk.Frame(box, style="Card.TFrame")
        self.rename_list.pack(fill="x")
        add = ttk.Frame(box, style="Card.TFrame")
        add.pack(fill="x", pady=(8, 0))
        names = instruments.instrument_names()
        self.rename_from = tk.StringVar()
        self.rename_to = tk.StringVar()
        ttk.Combobox(add, textvariable=self.rename_from, values=names, width=13).pack(side="left")
        ttk.Label(add, text="→", style="Card.TLabel").pack(side="left", padx=6)
        ttk.Combobox(add, textvariable=self.rename_to, values=names, width=13).pack(side="left")
        ttk.Button(add, text="Hinzufügen", command=self.add_rename).pack(side="left", padx=(8, 0))
        self._render_renames()

    def _render_renames(self) -> None:
        for child in self.rename_list.winfo_children():
            child.destroy()
        renames = self.app.settings.renames
        if not renames:
            ttk.Label(self.rename_list, text="Keine – Stimmen heißen wie erkannt.",
                      style="Card.Small.TLabel").pack(anchor="w")
        for source, target in sorted(renames.items(), key=lambda item: item[0].lower()):
            row = ttk.Frame(self.rename_list, style="Card.TFrame")
            row.pack(fill="x", pady=1)
            ttk.Label(row, text=f"{source}  →  {target}", style="Card.TLabel").pack(side="left")
            ttk.Button(row, text="entfernen", style="Card.Link.TButton", width=0,
                       command=lambda s=source: self.remove_rename(s)).pack(side="right")

    def add_rename(self) -> None:
        source = self._known(self.rename_from.get())
        target = self._known(self.rename_to.get())
        if not source or not target or source == target:
            messagebox.showwarning("Umbenennen", "Bitte zwei verschiedene Instrumente angeben, z. B. "
                                   "Kornett → Flügelhorn.", parent=self.canvas.winfo_toplevel())
            return
        self.app.settings.renames[source] = target
        self.rename_from.set("")
        self.rename_to.set("")
        self._renames_changed()

    def remove_rename(self, source: str) -> None:
        self.app.settings.renames.pop(source, None)
        self._renames_changed()

    def _renames_changed(self) -> None:
        instruments.set_renames(self.app.settings.renames)
        self._render_renames()
        self._update_scroll()
        self.app.save_settings()
        if self.app.has_results():
            self.app.status_text.set("Umbenennung gilt ab der nächsten Analyse")

    @staticmethod
    def _known(text: str) -> str:
        """Eingabe in Katalog-Schreibweise ("flügelhorn" -> "Flügelhorn"); Unbekanntes bleibt wie eingegeben."""
        text = text.strip()
        return next((n for n in instruments.instrument_names() if n.lower() == text.lower()), text)

    @staticmethod
    def _option(parent: ttk.Frame, text: str, hint: str | None, var: tk.Variable) -> None:
        ttk.Checkbutton(parent, text=text, variable=var, style="Card.TCheckbutton").pack(anchor="w", pady=(2, 0))
        if hint:
            ttk.Label(parent, text=hint, style="Card.Small.TLabel").pack(anchor="w", padx=(INDENT, 0), pady=(0, 8))

    # --- Verhalten ----------------------------------------------------------------------

    @staticmethod
    def _cache_files():
        folder = cache_dir()
        try:
            return [p for p in folder.rglob("*") if p.is_file()] if folder.is_dir() else []
        except OSError:
            return []

    def refresh_cache(self) -> None:
        total = 0
        for path in self._cache_files():
            try:
                total += path.stat().st_size
            except OSError:
                pass
        self.cache_text.set(f"Zwischenspeicher: {total / (1024 * 1024):.0f} MB ·")

    def clear_cache(self) -> None:
        if not messagebox.askyesno("Zwischenspeicher leeren",
                                   "Alle gespeicherten Leseergebnisse löschen? Die Noten werden beim "
                                   "nächsten Durchlauf neu gelesen.", parent=self.canvas.winfo_toplevel()):
            return
        for path in self._cache_files():
            try:
                path.unlink()
            except OSError:
                pass
        self.refresh_cache()

    def reset(self) -> None:
        d, app = Settings(), self.app
        app.ocr_if_empty.set(d.ocr_if_empty)
        app.correct_photos.set(d.correct_photos)
        app.use_cache.set(d.use_cache)
        app.custom_instruments.set(d.custom_instruments)
        app.exporter.template.set(d.naming_template)
        app.exporter.language.set(d.naming_language)
        app.exporter.tuning_style.set(d.tuning_style)
        app.theme_mode.set(d.theme)
        app.settings.renames = {}
        self._renames_changed()

    def _save_later(self) -> None:
        if self._save_job is not None:
            self.canvas.after_cancel(self._save_job)
        self._save_job = self.canvas.after(600, self._save_now)

    def _save_now(self) -> None:
        self._save_job = None
        self.app.save_settings()
