"""Reiter "Besetzung": Wer spielt welche Stimme? Grundlage für Musikerordner und Vollständigkeit."""

from __future__ import annotations

import tkinter as tk
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from typing import TYPE_CHECKING, List

from .instruments import instrument_names
from .program import Musician
from .review import CLEF_CHOICES, TUNING_CHOICES, canonical_instrument, normalize_voice

if TYPE_CHECKING:  # pragma: no cover
    from .gui import PdfNotesApp

COLUMNS = [("name", "Name", 160), ("instrument", "Instrument", 160), ("tuning", "Stimmung", 80),
           ("voice", "Stimme", 70), ("clef", "Schlüssel", 120), ("solo", "Solo", 50)]


class BandPanel:
    def __init__(self, parent: tk.Widget, app: "PdfNotesApp") -> None:
        self.app = app
        self.rows: List[Musician] = [m for m in (Musician.from_dict(d) for d in app.settings.band) if m]
        self.name = tk.StringVar()
        self.instrument = tk.StringVar()
        self.tuning = tk.StringVar()
        self.voice = tk.StringVar()
        self.clef = tk.StringVar()
        self.solo = tk.BooleanVar(value=False)
        self._build(parent)
        self.refresh()

    def _build(self, parent: tk.Widget) -> None:
        frame = tk.Frame(parent, padx=12, pady=12)
        frame.pack(fill="both", expand=True)
        tk.Label(frame, anchor="w", justify="left", text=(
            "Eine Zeile pro Musiker und Stimme. Wer mehrere Stimmen spielt (z. B. Flügelhorn und Trompete), "
            "bekommt mehrere Zeilen.\nGenutzt für die Ordner pro Musiker und den Abgleich im Prüfbericht. "
            "Stimmung und Stimme leer lassen, wenn egal.")).pack(fill="x")

        table = tk.Frame(frame)
        table.pack(fill="both", expand=True, pady=(8, 8))
        self.tree = ttk.Treeview(table, columns=[c[0] for c in COLUMNS], show="headings", selectmode="browse")
        for key, title, width in COLUMNS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, stretch=key in ("name", "instrument"))
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="left", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        form = tk.LabelFrame(frame, text="Eintrag", padx=8, pady=6)
        form.pack(fill="x")
        fields = [
            ("Name", tk.Entry(form, textvariable=self.name, width=22)),
            ("Instrument", ttk.Combobox(form, textvariable=self.instrument, values=instrument_names(), width=20)),
            ("Stimmung", ttk.Combobox(form, textvariable=self.tuning, values=TUNING_CHOICES, width=5, state="readonly")),
            ("Stimme", tk.Entry(form, textvariable=self.voice, width=8)),
            ("Schlüssel", ttk.Combobox(form, textvariable=self.clef, values=CLEF_CHOICES, width=15, state="readonly")),
        ]
        for column, (label, widget) in enumerate(fields):
            tk.Label(form, text=label).grid(row=0, column=column, sticky="w")
            widget.grid(row=1, column=column, sticky="we", padx=(0, 6))
        tk.Checkbutton(form, text="Solo", variable=self.solo).grid(row=1, column=len(fields))
        buttons = tk.Frame(form)
        buttons.grid(row=2, column=0, columnspan=len(fields) + 1, sticky="w", pady=(8, 0))
        tk.Button(buttons, text="Hinzufügen", command=self.add).pack(side="left")
        tk.Button(buttons, text="Ausgewählten ändern", command=self.update).pack(side="left", padx=6)
        tk.Button(buttons, text="Ausgewählten entfernen", command=self.remove).pack(side="left")

    # --- Daten ------------------------------------------------------------------

    def musicians(self) -> List[Musician]:
        return list(self.rows)

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for index, m in enumerate(self.rows):
            self.tree.insert("", "end", iid=str(index),
                             values=(m.name, m.instrument, m.tuning, m.voice, m.clef, "ja" if m.solo else ""))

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
        if not selection:
            return
        m = self.rows[int(selection[0])]
        self.name.set(m.name)
        self.instrument.set(m.instrument)
        self.tuning.set(m.tuning)
        self.voice.set(m.voice)
        self.clef.set(m.clef)
        self.solo.set(m.solo)
