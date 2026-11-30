"""Schritt "Export": Ziel & Ausgabe, Notenapps, Programm – und rechts Prüfbericht und Exportvorschau.

Die Exportvorschau zeigt den echten Plan aus ``plan_export`` (Ordner, Dateinamen, Metadaten); exportiert wird genau
dieser Plan über ``execute_plan``.
"""

from __future__ import annotations

import os
import threading
import tkinter as tk
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Dict, List, Optional, Tuple

from . import design
from .export import ExportOptions, selected_parts
from .naming import TEMPLATE_EXAMPLES, Naming, part_filename, unknown_fields
from .plan import ExportPlan, PlannedFile, execute_plan, plan_export
from .program import Musician, band_check
from .reports import check_roster

if TYPE_CHECKING:  # pragma: no cover
    from .core import DocumentResult
    from .gui import PdfNotesApp

_SYMBOLS = {"ok": "✓", "warn": "⚠", "err": "✕", "none": "–"}
_SYMBOL_STYLES = {"ok": "Card.Ok.TLabel", "warn": "Card.Warn.TLabel", "err": "Card.Err.TLabel",
                  "none": "Card.Muted.TLabel"}
_KIND_TEXT = {"part": "Einzelstimme", "book": "Mappe pro Stimme (Programm)", "musician_part": "Stimme im Musikerordner",
              "musician_book": "Persönliche Mappe", "report": "Übersicht für Excel (CSV)"}
_META_TEXT = (("title", "Titel"), ("author", "Komponist"), ("subject", "Stimme"), ("keywords", "Stichwörter"))
_STRUCTURES = (
    ("flat", "Flach", "Alles in einem Ordner", False, False),
    ("title", "Ordner pro Stück", "Je Stück ein Unterordner", True, False),
    ("instrument", "Ordner pro Instrument", "Je Instrument ein Ordner", False, True),
    ("both", "Stück › Instrument", "Stück, darin Instrument", True, True),
)
_PLACEHOLDER_HINT = ("Platzhalter: {Titel} {Instrument} {Instrumentname} {Stimmung} {Stimme} {Schlüssel} {Komponist}. "
                     "Die Vorlage gilt für alle Einzelstimmen.")


@dataclass
class ReportRow:
    """Eine Zeile des Prüfberichts. status: ok | warn | err | none; problems: (status, Text) je Befund."""

    status: str
    title: str
    text: str = ""
    actions: List[Tuple[str, Callable[[], None]]] = field(default_factory=list)
    problems: List[Tuple[str, str]] = field(default_factory=list)
    counted: bool = True


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _style_extras() -> None:
    c = design.colors()
    style = ttk.Style()
    style.configure("Example.TLabel", background=c["surface2"], foreground=c["ink"], font=design.FONTS["mono"])
    style.configure("TNotebook", background=c["bg"], borderwidth=0, tabmargins=(0, 0, 0, 0))
    # Reiter wie Karteikarten: der aktive hat die Kartenfläche und geht in den Inhalt über, die anderen
    # liegen ruhig auf dem Seitengrund. Gleiche Größe in beiden Zuständen, damit nichts springt.
    style.configure("TNotebook.Tab", background=c["bg"], foreground=c["muted"], font=design.FONTS["semibold"],
                    padding=(18, 8), borderwidth=1, bordercolor=c["line"], lightcolor=c["bg"],
                    darkcolor=c["bg"], focuscolor=c["bg"])
    style.map("TNotebook.Tab", background=[("selected", c["surface"]), ("active", c["surface2"])],
              foreground=[("selected", c["ink"]), ("active", c["ink"])],
              lightcolor=[("selected", c["surface"]), ("active", c["surface2"])],
              darkcolor=[("selected", c["surface"]), ("active", c["surface2"])],
              bordercolor=[("selected", c["line"])], padding=[("selected", (18, 8))],
              expand=[("selected", (0, 0, 0, 0))])
    style.configure("Compact.Treeview", rowheight=24)


class _Scroller(ttk.Frame):
    """Senkrecht scrollbarer Bereich; ``inner`` nimmt die Widgets auf, der Balken erscheint nur bei Bedarf."""

    def __init__(self, parent: tk.Misc, token: str = "bg", style: str = "TFrame") -> None:
        super().__init__(parent, style=style)
        self.canvas = tk.Canvas(self, highlightthickness=0, borderwidth=0)
        design.register(self.canvas, background=token)
        self.bar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = ttk.Frame(self.canvas, style=style)
        self._window = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", self._update)
        self.canvas.bind("<Configure>", self._resize)
        self.on_width: Optional[Callable[[int], None]] = None

    def _resize(self, event: tk.Event) -> None:
        self.canvas.itemconfigure(self._window, width=max(1, event.width))
        if self.on_width:
            self.on_width(event.width)
        self._update()

    def _update(self, _event=None) -> None:
        self.canvas.configure(scrollregion=(0, 0, 0, self.inner.winfo_reqheight()))

    def _set(self, first: str, last: str) -> None:
        self.bar.set(first, last)
        if float(first) <= 0.0 and float(last) >= 1.0:
            if self.bar.winfo_ismapped():
                self.bar.pack_forget()
        elif not self.bar.winfo_ismapped():
            self.bar.pack(side="right", fill="y", before=self.canvas)

    def scrollable(self) -> bool:
        return self.bar.winfo_ismapped()

    def to_top(self) -> None:
        self.canvas.yview_moveto(0)

    def scroll_to(self, widget: tk.Misc) -> None:
        """Scrollt so, dass ``widget`` (direktes Kind von ``inner``) am oberen Rand des Bereichs steht."""
        self.update_idletasks()
        height = self.inner.winfo_reqheight()
        if height <= 0:
            return
        self.canvas.yview_moveto(max(0.0, min(1.0, widget.winfo_y() / height)))


class _ChoiceCard(tk.Frame):
    """Wählbare Karte (Titel + kurzer Text); ausgewählt: Messing-Rahmen und -Tönung."""

    def __init__(self, parent: tk.Misc, title: str, sub: str, command: Callable[[], None]) -> None:
        super().__init__(parent, highlightthickness=1, cursor="hand2")
        self.selected = False
        self.title = tk.Label(self, text=title, font=design.FONTS["semibold"], anchor="w", cursor="hand2")
        self.sub = tk.Label(self, text=sub, font=design.FONTS["small"], anchor="w", justify="left", cursor="hand2",
                            wraplength=170)
        self.title.pack(fill="x", padx=12, pady=(9, 0))
        self.sub.pack(fill="x", padx=12, pady=(1, 9))
        for widget in (self, self.title, self.sub):
            widget.bind("<Button-1>", lambda _e: command())
        self.restyle()
        design.on_theme_change(self.restyle)

    def set_selected(self, selected: bool) -> None:
        self.selected = selected
        self.restyle()

    def restyle(self) -> None:
        c = design.colors()
        try:
            bg = c["accent_tint"] if self.selected else c["surface"]
            self.configure(background=bg, highlightbackground=c["accent"] if self.selected else c["line_strong"],
                           highlightcolor=c["accent"], highlightthickness=2 if self.selected else 1)
            self.title.configure(background=bg, foreground=c["ink"])
            self.sub.configure(background=bg, foreground=c["muted"])
        except tk.TclError:
            pass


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
        self.band_info = tk.StringVar()
        self.parts_text = tk.StringVar(value="Einzelstimmen")
        self.preview_mode = tk.StringVar(value="folders")
        self.preview_info = tk.StringVar()
        self.summary = tk.StringVar()
        self.plan: Optional[ExportPlan] = None
        self._counts: Dict[int, int] = {}
        self._rows: List[ReportRow] = []
        self._nodes: Dict[str, tuple] = {}
        self._scrollers: List[_Scroller] = []
        self._plan_job: Optional[str] = None
        self._drag_item: Optional[str] = None
        self._drag_moved = False
        self._plan_error = ""
        self._detail_wrap = 380
        self._kpi_values: Dict[str, int] = {}
        self._report_labels: List[ttk.Label] = []
        self._build(parent)
        for var in (self.template, self.language, self.tuning_style):
            var.trace_add("write", lambda *_: self.update_example())
        watched = (app.export_format, app.group_by_title, app.group_by_instrument, app.skip_copies, self.export_parts,
                   self.template, self.language, self.tuning_style, self.metadata, self.optimize, self.write_reports,
                   self.books, self.program_name, self.musician_folders, self.musician_books)
        for var in watched:
            var.trace_add("write", lambda *_: self.schedule_plan())
        for var in (app.group_by_title, app.group_by_instrument):
            var.trace_add("write", lambda *_: self._sync_structure())
        for var in (app.output_dir, app.export_format, self.optimize):
            var.trace_add("write", lambda *_: self._update_summary())
        self.preview_mode.trace_add("write", lambda *_: self._fill_preview())
        self._sync_structure()
        design.on_theme_change(self._restyle)
        _style_extras()
        design.on_theme_change(_style_extras)
        app.root.bind_all("<MouseWheel>", self._wheel, add="+")

    # --- Aufbau ---------------------------------------------------------------

    def _build(self, parent: tk.Widget) -> None:
        page = ttk.Frame(parent)
        page.pack(fill="both", expand=True)
        self.page = page
        page.columnconfigure(0, weight=1, uniform="col")
        page.columnconfigure(1, weight=1, uniform="col")
        page.rowconfigure(0, weight=1)
        left = _Scroller(page)
        self._scrollers.append(left)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        right = ttk.Frame(page)
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        self._build_left(left.inner)
        self._build_right(right)
        # „Exportieren“ steht in der Aktionsleiste; set_busy sperrt diesen Knopf
        self.export_button = self.app.step_button(3)
        self.app.set_step_action(3, "Exportieren", self.export, filled=True, enabled=True)
        bar = self.app.bar_summary(3)
        ttk.Label(bar, textvariable=self.summary, style="Bar.TLabel", justify="left", anchor="w").pack(
            side="left", fill="x", expand=True)
        self._summary_label = bar.winfo_children()[0]
        self.review_link = ttk.Button(bar, text="", style="Bar.Link.TButton", cursor="hand2",
                                      command=lambda: self.app.goto_review("review"))
        bar.bind("<Configure>", lambda e: self._summary_label.configure(wraplength=max(120, e.width - 150)))

    def _section(self, parent: tk.Widget, title: str, subtitle: str, first: bool = False) -> ttk.Frame:
        outer, box = design.card(parent, None, padding=(16, 14))
        outer.pack(fill="x", pady=(0 if first else 10, 0), padx=(0, 8))
        ttk.Label(box, text=title, style="Card.Title.TLabel", font=design.FONTS["heading"]).pack(anchor="w")
        ttk.Label(box, text=subtitle, style="Card.Small.TLabel").pack(anchor="w", pady=(0, 10))
        return box

    def _build_left(self, left: ttk.Frame) -> None:
        app = self.app

        # Ziel & Ausgabe
        box = self._section(left, "Ziel & Ausgabe", "Wohin und in welcher Struktur sollen die Dateien?", first=True)
        ttk.Label(box, text="Export-Ordner", style="Card.Small.TLabel").pack(anchor="w", pady=(0, 3))
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x")
        ttk.Entry(row, textvariable=app.output_dir).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Ordner …", command=app.choose_output_dir).pack(side="left", padx=(8, 0))
        ttk.Label(box, text="Ausgabestruktur", style="Card.Small.TLabel").pack(anchor="w", pady=(12, 4))
        grid = ttk.Frame(box, style="Card.TFrame")
        grid.pack(fill="x")
        grid.columnconfigure(0, weight=1, uniform="structure")
        grid.columnconfigure(1, weight=1, uniform="structure")
        self.structure_cards: Dict[str, _ChoiceCard] = {}
        for i, (key, title, sub, _t, _i) in enumerate(_STRUCTURES):
            card = _ChoiceCard(grid, title, sub, lambda k=key: self._choose_structure(k))
            card.grid(row=i // 2, column=i % 2, sticky="nsew", padx=(0 if i % 2 == 0 else 4, 4 if i % 2 == 0 else 0),
                      pady=(0 if i < 2 else 8, 0))
            self.structure_cards[key] = card
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x", pady=(12, 0))
        ttk.Checkbutton(row, textvariable=self.parts_text, variable=self.export_parts,
                        style="Card.TCheckbutton").pack(side="left")
        ttk.Combobox(row, textvariable=app.export_format, values=("pdf", "png"), state="readonly", width=4).pack(
            side="right")
        ttk.Label(row, text="Format", style="Card.Muted.TLabel").pack(side="right", padx=(0, 6))
        ttk.Checkbutton(box, text="Kopien derselben Stimme nur einmal", variable=app.skip_copies,
                        style="Card.TCheckbutton").pack(anchor="w", pady=(6, 0))
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x", pady=(12, 3))
        ttk.Label(row, text="Dateiname (Vorlage)", style="Card.Small.TLabel").pack(side="left")
        design.info_icon(row, _PLACEHOLDER_HINT).pack(side="left", padx=(6, 0))
        self.template_box = ttk.Combobox(box, textvariable=self.template, values=TEMPLATE_EXAMPLES)
        self.template_box.pack(fill="x")
        soft = ttk.Frame(box, style="Soft.TFrame", padding=(10, 7))
        soft.pack(fill="x", pady=(8, 0))
        ttk.Label(soft, text="BEISPIEL", style="Soft.Small.TLabel").pack(side="left")
        ttk.Label(soft, textvariable=self.example, style="Example.TLabel").pack(side="left", padx=(10, 0))
        for label, var, options in (("Sprache", self.language, (("Deutsch", "de"), ("Englisch", "en"))),
                                    ("Stimmung", self.tuning_style, (("B / Es", "de"), ("Bb / Eb", "en")))):
            line = ttk.Frame(box, style="Card.TFrame")
            line.pack(fill="x", pady=(8 if label == "Sprache" else 2, 0))
            ttk.Label(line, text=label, style="Card.Muted.TLabel", width=9).pack(side="left")
            for text, value in options:
                ttk.Radiobutton(line, text=text, value=value, variable=var, style="Card.TRadiobutton").pack(
                    side="left", padx=(0, 16))

        # Für Notenapps
        box = self._section(left, "Für Notenapps", "Angaben und Optimierung für Tablets und Notenreader")
        for text, variable, hint in (
            ("Titel, Komponist und Stimme ins PDF schreiben", self.metadata,
             "Notenapps wie forScore und MobileSheets zeigen diese Angaben an."),
            ("Für Tablets optimieren", self.optimize,
             "Schwarzweiß, Licht ausgleichen, Ränder abschneiden. Deutlich kleinere Dateien."),
            ("Übersicht und Vollständigkeit als CSV für Excel", self.write_reports,
             "Legt Übersicht.csv und, wenn die Stücke Besetzungslisten haben, Vollständigkeit.csv ab."),
        ):
            row = ttk.Frame(box, style="Card.TFrame")
            row.pack(fill="x", pady=(0, 4))
            ttk.Checkbutton(row, text=text, variable=variable, style="Card.TCheckbutton").pack(side="left")
            design.info_icon(row, hint).pack(side="left", padx=(6, 0))

        # Programm
        box = self._section(left, "Programm", "Mappen und Ordner pro Musiker aus den erkannten Stücken")
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x")
        ttk.Label(row, text="Name", style="Card.Muted.TLabel").pack(side="left")
        ttk.Entry(row, textvariable=self.program_name).pack(side="left", fill="x", expand=True, padx=(8, 0))
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x", pady=(8, 0))
        ttk.Checkbutton(row, text="Mappe pro Stimme", variable=self.books, style="Card.TCheckbutton").pack(side="left")
        design.info_icon(row, "Alle Stücke in Programmreihenfolge in einem PDF je Stimme, Lesezeichen pro Stück.").pack(
            side="left", padx=(6, 0))
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x", pady=(6, 0))
        ttk.Checkbutton(row, text="Ordner pro Musiker", variable=self.musician_folders,
                        style="Card.TCheckbutton").pack(side="left")
        ttk.Label(row, textvariable=self.band_info, style="Card.Muted.TLabel").pack(side="left", padx=(6, 6))
        ttk.Button(row, text="Besetzung bearbeiten", style="Card.Link.TButton", cursor="hand2",
                   command=lambda: app.open_panel("band")).pack(side="left")
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x", padx=(24, 0), pady=(6, 0))
        ttk.Checkbutton(row, text="mit persönlicher Mappe", variable=self.musician_books,
                        style="Card.TCheckbutton").pack(side="left")
        design.info_icon(row, "Zusätzlich zu den Einzelstimmen liegt im Ordner jedes Musikers eine Mappe mit "
                              "dessen Stimmen aller Stücke.").pack(side="left", padx=(6, 0))
        row = ttk.Frame(box, style="Card.TFrame")
        row.pack(fill="x", pady=(12, 4))
        self.order_title = ttk.Label(row, text="Reihenfolge der Stücke", style="Card.Small.TLabel")
        self.order_title.pack(side="left")
        ttk.Label(row, text="ziehen oder ↑ ↓", style="Card.Small.TLabel").pack(side="right")
        order_row = ttk.Frame(box, style="Card.TFrame")
        order_row.pack(fill="x")
        frame = ttk.Frame(order_row, style="Line.TFrame", padding=1)
        frame.pack(side="left", fill="x", expand=True)
        self.order_list = ttk.Treeview(frame, style="Compact.Treeview", columns=("n", "title", "count"), show=(),
                                       height=5, selectmode="browse")
        self.order_list.column("n", width=36, stretch=False, anchor="e")
        self.order_list.column("title", width=200, stretch=True, anchor="w")
        self.order_list.column("count", width=90, stretch=False, anchor="e")
        self.order_list.pack(side="left", fill="x", expand=True)
        order_bar = ttk.Scrollbar(frame, orient="vertical", command=self.order_list.yview)
        self.order_list.configure(yscrollcommand=order_bar.set)
        order_bar.pack(side="left", fill="y")
        self.order_list.bind("<ButtonPress-1>", self._drag_start)
        self.order_list.bind("<B1-Motion>", self._drag_move)
        self.order_list.bind("<ButtonRelease-1>", self._drag_end)
        buttons = ttk.Frame(order_row, style="Card.TFrame")
        buttons.pack(side="left", padx=(8, 0), anchor="n")
        ttk.Button(buttons, text="↑", width=3, padding=(0, 4), command=lambda: self.move(-1)).pack(side="top")
        ttk.Button(buttons, text="↓", width=3, padding=(0, 4), command=lambda: self.move(1)).pack(side="top",
                                                                                                  pady=(4, 0))

    def _build_right(self, right: ttk.Frame) -> None:
        # Kennzahlen
        tiles = ttk.Frame(right)
        tiles.pack(fill="x")
        self.kpis: Dict[str, tk.Label] = {}
        self._tiles: Dict[str, ttk.Frame] = {}
        for i, (key, label) in enumerate((("parts", "Stimmen"), ("musicians", "Musiker"), ("warn", "Warnungen"),
                                          ("err", "fehlt"))):
            tiles.columnconfigure(i, weight=1, uniform="kpi")
            outer, box = design.card(tiles, None, padding=(14, 8))
            outer.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 4, 4 if i < 3 else 0))
            value = tk.Label(box, text="0", font=design.FONTS["kpi"], anchor="w")
            value.pack(anchor="w")
            ttk.Label(box, text=label, style="Card.Small.TLabel").pack(anchor="w")
            self.kpis[key] = value
            self._tiles[key] = outer
        self._bind_click(self._tiles["warn"], self._warn_click)
        self._bind_click(self._tiles["err"], self._err_click)

        self.notebook = ttk.Notebook(right)
        self.notebook.pack(fill="both", expand=True, pady=(12, 0))
        report_frame = ttk.Frame(self.notebook, style="Line.TFrame", padding=1)
        self.notebook.add(report_frame, text="Prüfbericht")
        self.report_scroll = _Scroller(report_frame, token="surface", style="Card.TFrame")
        self.report_scroll.pack(fill="both", expand=True)
        self._scrollers.append(self.report_scroll)
        self.report_scroll.on_width = self._report_width

        preview = ttk.Frame(self.notebook, style="Line.TFrame", padding=1)
        self.notebook.add(preview, text="Exportvorschau")
        face = ttk.Frame(preview, style="Card.TFrame")
        face.pack(fill="both", expand=True)
        top = ttk.Frame(face, style="Card.TFrame", padding=(12, 8))
        top.pack(fill="x")
        for text, value in (("nach Ordnern", "folders"), ("nach Musikern", "musicians")):
            ttk.Radiobutton(top, text=text, value=value, variable=self.preview_mode,
                            style="Card.TRadiobutton").pack(side="left", padx=(0, 16))
        ttk.Label(top, textvariable=self.preview_info, style="Card.Small.TLabel").pack(side="right")
        ttk.Frame(face, style="Line.TFrame", height=1).pack(fill="x")
        # Details unten (feste Höhe), darüber die Baumansicht
        self.detail = ttk.Frame(face, style="Card.TFrame", padding=(14, 10))
        self.detail.pack(side="bottom", fill="x")
        ttk.Frame(face, style="Line.TFrame", height=1).pack(side="bottom", fill="x")
        body = ttk.Frame(face, style="Card.TFrame")
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(body, style="Compact.Treeview", columns=("piece", "voice"), selectmode="browse")
        self.tree.heading("#0", text="Datei", anchor="w")
        self.tree.heading("piece", text="Stück", anchor="w")
        self.tree.heading("voice", text="Stimme", anchor="w")
        self.tree.column("#0", width=230, minwidth=160, stretch=True)
        self.tree.column("piece", width=120, minwidth=70, stretch=False)
        self.tree.column("voice", width=150, minwidth=70, stretch=False)
        bar = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_details())
        self._restyle()

    def _restyle(self) -> None:
        c = design.colors()
        f = design.FONTS
        try:
            for key, color in (("parts", "ink"), ("musicians", "ink"), ("warn", "warn"), ("err", "err")):
                self.kpis[key].configure(background=c["surface"], foreground=c[color])
            self.tree.tag_configure("folder", font=f["semibold"])
            self.tree.tag_configure("warn", foreground=c["warn"])
            self.tree.tag_configure("err", foreground=c["err"])
            self.tree.tag_configure("dim", foreground=c["muted"])
        except tk.TclError:
            pass

    def _bind_click(self, widget: tk.Misc, action: Callable[[], None]) -> None:
        widget.bind("<Button-1>", lambda _e: action(), add="+")
        for child in widget.winfo_children():
            self._bind_click(child, action)

    def _set_cursor(self, widget: tk.Misc, cursor: str) -> None:
        """Setzt den Mauszeiger auf ``widget`` und alle Nachfahren."""
        try:
            widget.configure(cursor=cursor)
        except tk.TclError:
            pass
        for child in widget.winfo_children():
            self._set_cursor(child, cursor)

    def _wheel(self, event: tk.Event) -> None:
        try:
            widget = self.page.winfo_containing(event.x_root, event.y_root)
        except (tk.TclError, KeyError):
            return
        while widget is not None:
            if isinstance(widget, (ttk.Treeview, tk.Listbox, tk.Text, ttk.Combobox)):
                return
            for scroller in self._scrollers:
                if widget is scroller.canvas:
                    if scroller.scrollable() and scroller.canvas.winfo_viewable():
                        scroller.canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
                    return
            widget = widget.master

    # --- Inhalte ----------------------------------------------------------------

    @property
    def results(self) -> List["DocumentResult"]:
        return self.app.review.results

    def ordered_results(self) -> List["DocumentResult"]:
        return [self.results[i] for i in self.order]

    def naming(self) -> Naming:
        return Naming(self.template.get().strip() or TEMPLATE_EXAMPLES[0], self.language.get(), self.tuning_style.get())

    def musicians(self) -> List[Musician]:
        return self.app.band.musicians()

    def _options(self) -> ExportOptions:
        app = self.app
        return ExportOptions(
            export_format=app.export_format.get(), group_by_title=app.group_by_title.get(),
            group_by_instrument=app.group_by_instrument.get(), skip_copies=app.skip_copies.get(),
            naming=self.naming(), metadata=self.metadata.get(), optimize=self.optimize.get(),
            parts=self.export_parts.get(), reports=self.write_reports.get(), books=self.books.get(),
            program_name=self.program_name.get(), musicians=self.musicians(),
            musician_folders=self.musician_folders.get(), musician_books=self.musician_books.get())

    def load(self) -> None:
        """Nach einer Analyse: Reihenfolge wie in der Dateiliste, Programmname vorschlagen."""
        self.order = list(range(len(self.results)))
        if self.results and not self.program_name.get():
            first = self.results[0].path
            self.program_name.set(first.parent.name if not self.results[0].source.is_images else first.name)
        self.refresh()

    def refresh(self) -> None:
        self._counts = {i: sum(1 for p in r.assemble()[1] if p.label is not None) for i, r in enumerate(self.results)}
        self._fill_order()
        self.update_example()
        self._update_parts_text()
        self._build_report()
        self._compute_plan()

    def refresh_report(self) -> None:
        """Besetzung oder Reihenfolge haben sich geändert: Prüfbericht neu, Plan entprellt neu."""
        self._build_report()
        self.schedule_plan()

    # --- Struktur ----------------------------------------------------------------

    def _structure_key(self) -> str:
        by_title, by_instrument = self.app.group_by_title.get(), self.app.group_by_instrument.get()
        return next(k for k, _t, _s, t, i in _STRUCTURES if (t, i) == (by_title, by_instrument))

    def _choose_structure(self, key: str) -> None:
        for k, _t, _s, by_title, by_instrument in _STRUCTURES:
            if k == key:
                self.app.group_by_title.set(by_title)
                self.app.group_by_instrument.set(by_instrument)

    def _sync_structure(self) -> None:
        current = self._structure_key()
        for key, card in self.structure_cards.items():
            card.set_selected(key == current)
        self._update_summary()

    def _structure_name(self) -> str:
        key = self._structure_key()
        return next(t for k, t, *_ in _STRUCTURES if k == key)

    # --- Programmreihenfolge ---------------------------------------------------------

    def _fill_order(self) -> None:
        tree = self.order_list
        selected = tree.selection()
        tree.delete(*tree.get_children())
        for position, index in enumerate(self.order, start=1):
            count = self._counts.get(index, 0)
            tree.insert("", tk.END, iid=str(index), values=(f"{position}.", self.results[index].title,
                                                           _plural(count, "Stimme", "Stimmen")))
        for item in selected:
            if tree.exists(item):
                tree.selection_set(item)
        self.order_title.configure(text=f"Reihenfolge der Stücke ({len(self.order)})")

    def move(self, step: int) -> None:
        selection = self.order_list.selection()
        if not selection:
            return
        index = int(selection[0])
        position = self.order.index(index)
        target = position + step
        if 0 <= target < len(self.order):
            self.order[position], self.order[target] = self.order[target], self.order[position]
            self._fill_order()
            self.order_list.selection_set(str(index))
            self.order_list.see(str(index))
            self.refresh_report()

    def _drag_start(self, event: tk.Event) -> None:
        self._drag_item = self.order_list.identify_row(event.y) or None
        self._drag_moved = False

    def _drag_move(self, event: tk.Event) -> str:
        item = self._drag_item
        if item is None:
            return "break"
        tree = self.order_list
        target = tree.identify_row(event.y)
        if not target:
            target = str(self.order[0] if event.y < 0 else self.order[-1])
        if target != item:
            a, b = self.order.index(int(item)), self.order.index(int(target))
            self.order.insert(b, self.order.pop(a))
            self._fill_order()
            tree.selection_set(item)
            self._drag_moved = True
        return "break"

    def _drag_end(self, _event: tk.Event) -> None:
        item = self._drag_item
        if item is not None and self.order_list.exists(item):
            self.order_list.selection_set(item)
        if self._drag_moved:
            self.refresh_report()
        self._drag_item = None

    # --- Beispiel, Zählung ------------------------------------------------------------

    def update_example(self) -> None:
        unknown = unknown_fields(self.template.get())
        if unknown:
            self.example.set("Unbekannter Platzhalter: " + ", ".join("{" + u + "}" for u in unknown))
            return
        for result in self.results:
            _, parts = result.assemble()
            part = next((p for p in parts if p.label is not None), None)
            if part is not None:
                self.example.set(part_filename(result.title, part, self.naming(), result.composer) + ".pdf")
                return
        self.example.set("erscheint nach der Analyse")

    def _update_parts_text(self) -> None:
        if not self.results:
            self.parts_text.set("Einzelstimmen")
            return
        skip = self.app.skip_copies.get()
        total = sum(len(selected_parts([p for p in r.assemble()[1] if p.label is not None], skip))
                    for r in self.results)
        self.parts_text.set(f"Einzelstimmen ({total})")

    # --- Prüfbericht --------------------------------------------------------------------

    def _review_action(self) -> None:
        self.app.goto_review("review")

    def _document_action(self, index: int, filter: str = "all") -> None:
        self.app.goto_review(filter, index)

    def report_rows(self) -> List[ReportRow]:
        """Offene Prüfungen, Besetzung und je Stück eine Zeile mit allen Befunden."""
        rows: List[ReportRow] = []
        open_reviews = self.app.review.review_count()
        if open_reviews:
            rows.append(ReportRow("warn", f"{_plural(open_reviews, 'Seite', 'Seiten')} noch ungeprüft",
                                  "Sie werden so exportiert, wie sie erkannt wurden.",
                                  [("Prüfen →", self._review_action)], counted=False))
        musicians = self.musicians()
        band_action = ("Besetzung →", lambda: self.app.open_panel("band"))
        if not musicians:
            rows.append(ReportRow("none", "Keine Besetzung eingetragen",
                                  "Ohne Besetzung kann nicht geprüft werden, wer welche Stimme bekommt.",
                                  [band_action], counted=False))
        for index in self.order:
            result = self.results[index]
            problems: List[Tuple[str, str]] = []
            actions: List[Tuple[str, Callable[[], None]]] = []

            def add_action(label: str, fn: Callable[[], None]) -> None:
                if all(label != existing for existing, _ in actions):
                    actions.append((label, fn))

            analyses, _parts = result.assemble()
            pages = [result.scans[i].page_label for i, a in enumerate(analyses) if a.needs_review]
            if pages:
                word = "Seite" if len(pages) == 1 else "Seiten"
                problems.append(("warn", f"{word} {', '.join(pages)} ungeprüft"))
                add_action(f"Seite {pages[0]} →" if len(pages) == 1 else "Stück prüfen →",
                           lambda i=index: self._document_action(i, "review"))
            checks = check_roster(result)
            for check in checks:
                if not check.ok:
                    problems.append(("err" if check.status == "fehlt" else "warn",
                                     f"Besetzungsliste: {check.entry.count} × {check.entry.text} ({check.status})"))
                    add_action("Stück prüfen →", lambda i=index: self._document_action(i))
            for _title, musician in band_check([result], musicians):
                problems.append(("err", f"keine Stimme für {musician.name}"))
                add_action(*band_action)
            if problems:
                status = "err" if any(s == "err" for s, _ in problems) else "warn"
                text = "\n".join(t for _, t in problems)
            else:
                status = "ok"
                count = self._counts.get(index, 0)
                text = _plural(count, "Stimme", "Stimmen") + (" · Besetzungsliste vollständig" if checks else "")
            rows.append(ReportRow(status, result.title, text, actions, problems))
        return rows

    def _build_report(self) -> None:
        names = len({m.name.strip() for m in self.musicians()})
        self.band_info.set(f"· {names} Musiker ·" if names else "· noch keine Besetzung ·")
        self._rows = self.report_rows() if self.results else []
        inner = self.report_scroll.inner
        for child in inner.winfo_children():
            child.destroy()
        self._report_labels = []
        self._report_lines: List[tk.Misc] = []
        if not self._rows:
            ttk.Label(inner, text="Noch keine Analyse.", style="Card.Muted.TLabel", padding=14).pack(anchor="w")
            self._update_kpis()
            return
        for i, row in enumerate(self._rows):
            if i:
                ttk.Frame(inner, style="Line.TFrame", height=1).pack(fill="x")
            line = ttk.Frame(inner, style="Card.TFrame", padding=(14, 9))
            line.pack(fill="x")
            self._report_lines.append(line)
            line.columnconfigure(1, weight=1)
            ttk.Label(line, text=_SYMBOLS[row.status], style=_SYMBOL_STYLES[row.status],
                      font=design.FONTS["semibold"], width=2).grid(row=0, column=0, rowspan=2, sticky="nw")
            ttk.Label(line, text=row.title, style="Card.Title.TLabel").grid(row=0, column=1, sticky="w")
            if row.text:
                detail = ttk.Label(line, text=row.text, style="Card.Small.TLabel", justify="left", wraplength=300)
                detail.grid(row=1, column=1, sticky="w")
                self._report_labels.append(detail)
            if row.actions:
                actions = ttk.Frame(line, style="Card.TFrame")
                actions.grid(row=0, column=2, rowspan=2, sticky="e", padx=(12, 0))
                for label, fn in row.actions:
                    ttk.Button(actions, text=label, padding=(10, 3), command=fn).pack(fill="x", pady=1)
        self._report_width(self.report_scroll.canvas.winfo_width())
        self._update_kpis()

    def _report_width(self, width: int) -> None:
        wrap = max(160, width - 14 - 14 - 26 - 12 - 130)
        for label in self._report_labels:
            try:
                if int(label.cget("wraplength")) != wrap:
                    label.configure(wraplength=wrap)
            except (tk.TclError, ValueError):
                pass

    def _update_kpis(self) -> None:
        results = self.results
        counted = [row for row in self._rows if row.counted]
        warn = sum(1 for row in counted for s, _ in row.problems if s == "warn")
        err = sum(1 for row in counted for s, _ in row.problems if s == "err")
        names = len({m.name.strip() for m in self.musicians()}) if results else 0
        parts = sum(self._counts.values()) if results else 0
        for key, value in (("parts", parts), ("musicians", names), ("warn", warn), ("err", err)):
            self.kpis[key].configure(text=str(value))
        c = design.colors()
        self.kpis["warn"].configure(foreground=c["warn"] if warn else c["muted"])
        self.kpis["err"].configure(foreground=c["err"] if err else c["muted"])
        self._kpi_values = {"parts": parts, "musicians": names, "warn": warn, "err": err}
        for key in ("warn", "err"):  # nur anklickbar (Hand), wenn es etwas zu zeigen gibt
            self._set_cursor(self._tiles[key], "hand2" if self._kpi_values[key] else "")
        self._update_summary()

    def _show_report_tab(self) -> None:
        self.notebook.select(0)
        self.report_scroll.to_top()

    def _scroll_to_status(self, status: str) -> bool:
        """Zeigt den Prüfbericht und scrollt zur ersten Zeile mit diesem Status; sonst nur Berichtsanfang."""
        self.notebook.select(0)
        lines = getattr(self, "_report_lines", [])
        for row, line in zip(self._rows, lines):
            if row.status == status:
                self.report_scroll.scroll_to(line)
                return True
        self.report_scroll.to_top()
        return False

    def _warn_click(self) -> None:
        if self._kpi_values.get("warn", 0) == 0:
            return
        if self.app.review.review_count():
            self.app.goto_review("review")
        else:
            self._scroll_to_status("warn")

    def _show_missing_voice(self) -> bool:
        """Zeigt in der Exportvorschau (nach Musikern) den ersten Musiker mit Lücke; False, wenn nicht möglich."""
        if self.plan is None or not self.plan.missing or self.preview_mode.get() != "musicians":
            return False
        for _title, musician in self.plan.missing:
            iid = "m:" + musician.name.strip()
            if self.tree.exists(iid):
                self.notebook.select(1)
                self.tree.item(iid, open=True)
                self.tree.selection_set(iid)
                self.tree.see(iid)
                return True
        return False

    def _err_click(self) -> None:
        if self._kpi_values.get("err", 0) == 0:
            return
        if not self._show_missing_voice():
            self._scroll_to_status("err")

    # --- Exportvorschau ---------------------------------------------------------------------

    def schedule_plan(self, delay: int = 300) -> None:
        if self._plan_job is not None:
            self.page.after_cancel(self._plan_job)
        self._update_parts_text()
        self._plan_job = self.page.after(delay, self._compute_plan)

    def _compute_plan(self) -> None:
        if self._plan_job is not None:
            self.page.after_cancel(self._plan_job)
            self._plan_job = None
        self.plan = None
        self._plan_error = ""
        if self.results:
            try:
                self.plan = plan_export(self.results, self.ordered_results(), options=self._options())
            except Exception as exc:  # noqa: BLE001 - z. B. unbekannter Platzhalter in der Vorlage
                self._plan_error = str(exc) or exc.__class__.__name__
        self._fill_preview()
        self._update_summary()

    def _output_name(self) -> str:
        path = Path(self.app.output_dir.get() or ".")
        return path.name or str(path)

    def _fill_preview(self) -> None:
        tree = self.tree
        open_nodes = {i for i in self._nodes if tree.exists(i) and tree.item(i, "open")}
        selected = tree.selection()
        selected_key = self._nodes.get(selected[0], (None,))[0:2] if selected else None
        tree.delete(*tree.get_children())
        self._nodes = {}
        plan = self.plan
        if plan is None or not plan.files:
            self.preview_info.set(("Vorschau nicht möglich: " + self._plan_error) if self._plan_error else
                                  ("Noch keine Analyse" if not self.results else
                                   "Mit diesen Einstellungen entstehen keine Dateien"))
            self._show_details()
            return
        if self.preview_mode.get() == "folders":
            self._fill_by_folder(plan)
        else:
            self._fill_by_musician(plan)
        for iid in open_nodes:
            if tree.exists(iid):
                tree.item(iid, open=True)
        if selected_key:
            for iid, node in self._nodes.items():
                if node[0:2] == selected_key:
                    tree.selection_set(iid)
                    tree.see(iid)
                    break
        self._show_details()

    def _file_values(self, file: PlannedFile) -> tuple:
        return (file.piece or ("Programm" if file.kind != "report" else ""), file.part_label if file.kind != "report"
                else "")

    def _fill_by_folder(self, plan: ExportPlan) -> None:
        tree = self.tree
        groups = plan.by_folder()
        nodes: Dict[str, str] = {}
        counts: Dict[str, int] = {"": len(plan.files)}

        def ensure(key: str) -> str:
            if key in nodes:
                return nodes[key]
            parent = ensure(key.rsplit("/", 1)[0] if "/" in key else "") if key else ""
            iid = "d:" + key if key else "d:"
            tree.insert(parent, tk.END, iid=iid, text=key.rsplit("/", 1)[-1], tags=("folder",))
            self._nodes[iid] = ("folder", key)
            nodes[key] = iid
            return iid

        tree.insert("", tk.END, iid="d:", text=self._output_name(), tags=("folder",), open=True)
        self._nodes["d:"] = ("folder", "")
        nodes[""] = "d:"
        for key, files in groups.items():
            if key:
                ensure(key)
            parts = key.split("/") if key else []
            for depth in range(1, len(parts) + 1):
                prefix = "/".join(parts[:depth])
                counts[prefix] = counts.get(prefix, 0) + len(files)
        for key, count in counts.items():
            if key in nodes:
                tree.item(nodes[key], text=f"{tree.item(nodes[key], 'text').split('  (')[0]}  ({count})")
        for key, files in groups.items():
            for file in files:
                self._insert_file(nodes[key], "p:" + file.path.as_posix(), file)
        folders = sum(1 for k in nodes if k)
        self.preview_info.set(f"{_plural(len(plan.files), 'Datei', 'Dateien')} · "
                              f"{_plural(folders, 'Ordner', 'Ordner')}")
        if folders <= 12:
            for iid in nodes.values():
                tree.item(iid, open=True)

    def _fill_by_musician(self, plan: ExportPlan) -> None:
        tree = self.tree
        groups = plan.by_musician()
        if not self.musicians():
            self.preview_info.set("Keine Besetzung eingetragen")
            return
        if not plan.options.musician_folders:
            self.preview_info.set("„Ordner pro Musiker“ ist ausgeschaltet")
            return
        missing: Dict[str, List[str]] = {}
        for title, musician in plan.missing:
            missing.setdefault(musician.name.strip(), []).append(title)
        total = 0
        for name, files in groups.items():
            iid = "m:" + name
            gaps = missing.get(name, [])
            tags = ("folder", "err") if gaps and not files else ("folder",)
            tree.insert("", tk.END, iid=iid, text=f"{name}  ({len(files)})", tags=tags)
            self._nodes[iid] = ("musician", name)
            for file in files:
                self._insert_file(iid, f"m:{name}/" + file.path.as_posix(), file)
            for title in gaps:
                gap = f"x:{name}/{title}"
                tree.insert(iid, tk.END, iid=gap, text="✕ keine Stimme", values=(title, ""), tags=("err",))
                self._nodes[gap] = ("gap", name, title)
            total += len(files)
            if len(groups) <= 12:
                tree.item(iid, open=True)
        self.preview_info.set(f"{len(groups)} Musiker · {_plural(total, 'Datei', 'Dateien')}")

    def _insert_file(self, parent: str, iid: str, file: PlannedFile) -> None:
        text = ("⚠ " if file.warnings else "") + file.name
        self.tree.insert(parent, tk.END, iid=iid, text=text, values=self._file_values(file),
                         tags=("warn",) if file.warnings else ())
        self._nodes[iid] = ("file", file.path.as_posix(), file)

    def _detail_row(self, row: int, label: str, value: str, style: str = "Card.TLabel") -> None:
        ttk.Label(self.detail, text=label, style="Card.Small.TLabel", width=10).grid(row=row, column=0, sticky="nw")
        ttk.Label(self.detail, text=value, style=style, justify="left", wraplength=self._detail_wrap).grid(
            row=row, column=1, sticky="nw", pady=1)

    def _show_details(self) -> None:
        detail = self.detail
        for child in detail.winfo_children():
            child.destroy()
        self._detail_wrap = max(200, self.tree.winfo_width() - 130) if self.tree.winfo_width() > 1 else 380
        selected = self.tree.selection()
        node = self._nodes.get(selected[0]) if selected else None
        if node is None:
            ttk.Label(detail, text="Datei oder Ordner auswählen, um Details zu sehen.",
                      style="Card.Muted.TLabel").grid(row=0, column=0, sticky="w")
            return
        detail.columnconfigure(1, weight=1)
        kind = node[0]
        row = 0
        if kind == "file":
            file: PlannedFile = node[2]
            items = [("Pfad", file.path.as_posix()), ("Art", _KIND_TEXT.get(file.kind, file.kind)),
                     ("Stück", file.piece or ""), ("Stimme", file.part_label), ("Musiker", file.musician or ""),
                     ("Herkunft", file.origin)]
            for label, value in items:
                if value:
                    self._detail_row(row, label, value)
                    row += 1
            meta = [f"{name}: {file.metadata[key]}" for key, name in _META_TEXT if file.metadata.get(key)]
            if meta:
                self._detail_row(row, "Metadaten", "\n".join(meta))
            elif file.kind != "report":
                self._detail_row(row, "Metadaten", "keine (nur bei PDF mit eingeschalteter Option)",
                                 "Card.Muted.TLabel")
            row += 1 if (meta or file.kind != "report") else 0
            for warning in file.warnings:
                self._detail_row(row, "⚠ Hinweis" if row else "Hinweis", warning, "Card.Warn.TLabel")
                row += 1
        elif kind == "folder":
            key = node[1]
            files = [f for f in (self.plan.files if self.plan else []) if f.folder == key or f.folder.startswith(key + "/")
                     or not key]
            self._detail_row(0, "Ordner", key or f"{self._output_name()} (Exportordner)")
            self._detail_row(1, "Inhalt", _plural(len(files), "Datei", "Dateien"))
            warned = sum(1 for f in files if f.warnings)
            if warned:
                self._detail_row(2, "Hinweise", _plural(warned, "Datei mit Hinweis", "Dateien mit Hinweis"),
                                 "Card.Warn.TLabel")
        elif kind == "musician":
            files = self.plan.by_musician().get(node[1], []) if self.plan else []
            self._detail_row(0, "Musiker", node[1])
            self._detail_row(1, "Bekommt", _plural(len(files), "Datei", "Dateien"))
        elif kind == "gap":
            self._detail_row(0, "Musiker", node[1])
            self._detail_row(1, "Stück", node[2])
            self._detail_row(2, "Problem", "Im Stück gibt es keine passende Stimme.", "Card.Err.TLabel")
            ttk.Button(detail, text="Besetzung →", padding=(10, 3), command=lambda: self.app.open_panel("band")).grid(
                row=3, column=1, sticky="w", pady=(4, 0))

    # --- Aktionsleiste --------------------------------------------------------------------

    def _short_path(self, text: str, limit: int = 34) -> str:
        return text if len(text) <= limit else "…" + text[-(limit - 1):]

    def _update_summary(self) -> None:
        if not self.results:
            self.summary.set("")
            return
        values = self._kpi_values
        fmt = str(self.app.export_format.get()).upper() + (" (optimiert)" if self.optimize.get() else "")
        pieces = [_plural(values.get("parts", 0), "Stimme", "Stimmen")]
        if values.get("musicians"):
            pieces.append(_plural(values["musicians"], "Musiker", "Musiker"))
        pieces += [self._structure_name(), fmt, "Ziel: " + self._short_path(self.app.output_dir.get())]
        self.summary.set(" · ".join(pieces))
        open_reviews = self.app.review.review_count()
        if open_reviews:
            self.review_link.configure(text=f"⚠ {_plural(open_reviews, 'Seite', 'Seiten')} ungeprüft")
            if not self.review_link.winfo_ismapped():
                self.review_link.pack(side="left", padx=(14, 0))
        else:
            self.review_link.pack_forget()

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
        options = self._options()
        plan = plan_export(self.results, self.ordered_results(), options=options)
        if not plan.files:
            messagebox.showinfo("Hinweis", "Mit diesen Einstellungen entstehen keine Dateien.")
            return
        open_reviews = app.review.review_count()
        if open_reviews and not messagebox.askyesno(
            "Noch nicht alles geprüft",
            f"{open_reviews} Seiten sind noch mit ⚠ markiert und werden so exportiert, wie sie erkannt wurden.\n\n"
            "Trotzdem exportieren?",
        ):
            return
        output_dir = Path(app.output_dir.get())
        results = list(self.results)  # Tkinter-Variablen dürfen nur im Hauptthread gelesen werden
        app.save_settings()
        app.set_busy(True)
        app.status_text.set("Exportiere …")
        app.set_progress(0.0)

        def progress(done: int, total: int, text: str) -> None:
            def show() -> None:
                app.set_progress(done / total if total else 1.0)
                app.status_text.set(f"Exportiere {done}/{total}" + (f": {text}" if text else ""))

            app.post(show)

        def work() -> None:
            try:
                written, errors = execute_plan(plan, results, output_dir, options, progress)
            except Exception as exc:  # pragma: no cover - UI path
                written, errors = [], [str(exc)]
            app.post(lambda: self._done(output_dir, plan, written, errors))

        threading.Thread(target=work, daemon=True).start()

    def _done(self, output_dir: Path, plan: ExportPlan, written: List[Path], errors: List[str]) -> None:
        app = self.app
        app.set_busy(False)
        app.set_progress(None)
        app.status_text.set("Export fertig" if not errors else "Export mit Fehlern")
        parts = [(plan.count("part") + plan.count("musician_part"), "Einzelstimmen"),
                 (plan.count("book") + plan.count("musician_book"), "Mappen"), (plan.count("report"), "CSV")]
        summary = ", ".join(f"{n} {name}" for n, name in parts if n)
        message = f"Exportiert: {len(written)} Dateien ({summary})\nnach {output_dir}"
        if errors:
            messagebox.showerror("Export mit Fehlern", message + "\n\nFehler:\n" + "\n".join(errors))
        elif hasattr(os, "startfile") and messagebox.askyesno("Export fertig", message + "\n\nOrdner öffnen?"):
            os.startfile(output_dir)  # type: ignore[attr-defined]
