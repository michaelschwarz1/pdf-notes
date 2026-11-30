"""Seitenpanel "Besetzung": Wer spielt welche Stimme? Grundlage für Musikerordner und Vollständigkeit."""

from __future__ import annotations

import tkinter as tk
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from typing import TYPE_CHECKING, List

from . import design
from .instruments import instrument_names
from .program import Musician
from .review import CLEF_CHOICES, TUNING_CHOICES, canonical_instrument, normalize_voice

if TYPE_CHECKING:  # pragma: no cover
    from .gui import PdfNotesApp

COLUMNS = [("name", "Name", 120, True), ("instrument", "Instrument", 130, True), ("tuning", "Stimmung", 72, False),
           ("voice", "Stimme", 60, False), ("clef", "Schlüssel", 104, False), ("solo", "Solo", 44, False)]


class BandPanel:
    def __init__(self, parent: tk.Widget, app: "PdfNotesApp") -> None:
        self.app = app
        content, _footer, self.subtitle = app.make_drawer("Besetzung")  # Inhalt im Seitenpanel
        self.rows: List[Musician] = [m for m in (Musician.from_dict(d) for d in app.settings.band) if m]
        self.name = tk.StringVar()
        self.instrument = tk.StringVar()
        self.tuning = tk.StringVar()
        self.voice = tk.StringVar()
        self.clef = tk.StringVar()
        self.solo = tk.BooleanVar(value=False)
        self.selected = tk.StringVar()
        self._build(content)
        self.refresh()

    def _build(self, parent: ttk.Frame) -> None:
        ttk.Label(parent, style="Muted.TLabel", justify="left", wraplength=540, text=(
            "Wer spielt welche Stimme? Damit legt der Export einen Ordner pro Musiker an und meldet fehlende "
            "Stimmen. Wer mehrere Stimmen spielt (z. B. Flügelhorn und Trompete), bekommt mehrere Zeilen. "
            "Stimmung und Stimme leer lassen, wenn egal.")).pack(fill="x", pady=(0, 12))

        # Formular
        outer, form = design.card(parent, padding=(14, 12))
        outer.pack(fill="x")
        for column in range(6):
            form.columnconfigure(column, weight=1, uniform="band")

        def field(label: str, widget: tk.Widget, row: int, column: int, span: int, last: bool) -> None:
            ttk.Label(form, text=label, style="Card.Small.TLabel").grid(row=row, column=column, columnspan=span,
                                                                         sticky="w", pady=(0, 3))
            widget.grid(row=row + 1, column=column, columnspan=span, sticky="we", padx=(0, 0 if last else 8),
                        pady=(0, 10))

        field("Name", ttk.Entry(form, textvariable=self.name), 0, 0, 3, False)
        field("Instrument", ttk.Combobox(form, textvariable=self.instrument, values=instrument_names()), 0, 3, 3, True)
        field("Stimmung", ttk.Combobox(form, textvariable=self.tuning, values=TUNING_CHOICES, state="readonly"),
              2, 0, 2, False)
        field("Stimme", ttk.Entry(form, textvariable=self.voice), 2, 2, 2, False)
        field("Schlüssel", ttk.Combobox(form, textvariable=self.clef, values=CLEF_CHOICES, state="readonly"),
              2, 4, 2, True)
        ttk.Checkbutton(form, text="Solo", variable=self.solo, style="Card.TCheckbutton").grid(
            row=4, column=0, columnspan=3, sticky="w")
        ttk.Button(form, text="Hinzufügen", style="Primary.TButton", command=self.add).grid(
            row=4, column=3, columnspan=3, sticky="e")

        # Tabelle
        outer, self.table = design.card(parent, padding=(0, 0))
        outer.pack(fill="both", expand=True, pady=(12, 0))
        self.list_area = ttk.Frame(self.table, style="Card.TFrame")
        self.list_area.pack(fill="both", expand=True)
        self.action_row = ttk.Frame(self.list_area, style="Card.TFrame", padding=(14, 8))
        self.action_row.pack(fill="x", side="bottom")
        ttk.Frame(self.list_area, style="Line.TFrame", height=1).pack(fill="x", side="bottom")
        holder = ttk.Frame(self.list_area, style="Card.TFrame")
        holder.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(holder, columns=[c[0] for c in COLUMNS], show="headings", selectmode="browse",
                                 height=6)
        for key, title, width, stretch in COLUMNS:
            self.tree.heading(key, text=title, anchor="w")
            self.tree.column(key, width=width, minwidth=40, stretch=stretch, anchor="w")
        scrollbar = ttk.Scrollbar(holder, orient="vertical", command=self.tree.yview)

        def scroll_set(first, last):
            scrollbar.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                scrollbar.pack_forget()
            elif not scrollbar.winfo_ismapped():
                scrollbar.pack(side="left", fill="y")

        self.tree.configure(yscrollcommand=scroll_set)
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        ttk.Label(self.action_row, textvariable=self.selected, style="Card.Muted.TLabel").pack(side="left")
        self.remove_button = ttk.Button(self.action_row, text="Entfernen", style="Card.Danger.Link.TButton",
                                        width=0, command=self.remove)
        self.remove_button.pack(side="right")
        self.change_button = ttk.Button(self.action_row, text="Ändern", command=self.update)
        self.change_button.pack(side="right", padx=(0, 12))

        self.empty = design.EmptyState(self.table, icon="people", title="Noch keine Besetzung",
                                       text="Optional. Nur nötig für Ordner pro Musiker und den Abgleich "
                                            "im Prüfbericht.")

    # --- Daten ------------------------------------------------------------------

    def musicians(self) -> List[Musician]:
        return list(self.rows)

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for index, m in enumerate(self.rows):
            self.tree.insert("", "end", iid=str(index),
                             values=(m.name, m.instrument, m.tuning, m.voice, m.clef, "✓" if m.solo else ""))
        if self.rows:
            self.empty.pack_forget()
            self.list_area.pack(fill="both", expand=True)
        else:
            self.list_area.pack_forget()
            self.empty.pack(fill="both", expand=True)
        names = {m.name.strip().lower() for m in self.rows}
        self.subtitle.set(f"{len(names)} Musiker, {len(self.rows)} Stimmen" if self.rows else "")
        self._update_selection()

    @staticmethod
    def _describe(m: Musician) -> str:
        parts = [m.name, m.instrument + (f" in {m.tuning}" if m.tuning else "")]
        if m.voice:
            parts.append(f"{m.voice}. Stimme")
        return ", ".join(parts)

    def _update_selection(self) -> None:
        selection = self.tree.selection()
        valid = bool(selection) and int(selection[0]) < len(self.rows)
        state = "!disabled" if valid else "disabled"
        self.change_button.state([state])
        self.remove_button.state([state])
        if valid:
            self.selected.set("Ausgewählt: " + self._describe(self.rows[int(selection[0])]))
        else:
            self.selected.set("Zeile wählen, um sie zu ändern oder zu entfernen")

    def _from_form(self) -> Musician | None:
        name, instrument = self.name.get().strip(), canonical_instrument(self.instrument.get())
        if not name or not instrument:
            messagebox.showwarning("Besetzung", "Bitte mindestens Name und Instrument angeben.")
            return None
        return Musician(name, instrument, self.tuning.get(), normalize_voice(self.voice.get()), self.clef.get(),
                        self.solo.get())

    def _save(self) -> None:
        self.app.settings.band = [m.to_dict() for m in self.rows]
        self.app.save_settings()
        self.refresh()
        self.app.update_band_count()
        self.app.exporter.refresh_report()

    def add(self) -> None:
        musician = self._from_form()
        if musician:
            self.rows.append(musician)
            self.rows.sort(key=lambda m: (m.name.lower(), m.instrument))
            self._save()

    def update(self) -> None:
        selection = self.tree.selection()
        musician = self._from_form() if selection else None
        if musician:
            self.rows[int(selection[0])] = musician
            self._save()

    def remove(self) -> None:
        selection = self.tree.selection()
        if selection:
            del self.rows[int(selection[0])]
            self._save()

    def _on_select(self, _event=None) -> None:
        selection = self.tree.selection()
        self._update_selection()
        if not selection:
            return
        m = self.rows[int(selection[0])]
        self.name.set(m.name)
        self.instrument.set(m.instrument)
        self.tuning.set(m.tuning)
        self.voice.set(m.voice)
        self.clef.set(m.clef)
        self.solo.set(m.solo)
