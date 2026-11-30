"""Prüfansicht: Seitenliste, Vorschau und manuelle Zuordnung vor dem Export."""

from __future__ import annotations

import re
import threading
import tkinter as tk
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from PIL import Image, ImageTk

from . import design
from .fitzlock import FITZ_LOCK
from .sources import open_document

from .core import (
    CONTINUATION, HEADER_FRACTION, IGNORE, REGION_HEADER_FRACTION, ROSTER, START, DocumentResult, PageAnalysis,
    PageDecision, PageScan, Part, can_rotate, read_page_rotated, replace_scan,
)
from .instruments import TUNINGS, PartLabel, instrument_names, renamed
from .program import select_part

if TYPE_CHECKING:  # pragma: no cover
    from .gui import PdfNotesApp

SOURCE_LABELS = {
    "kopf": "Kopfzeile",
    "seite": "Seiteninhalt",
    "folgeseite": "Folgeseite",
    "besetzung": "Besetzungsliste",
    "unbekannt": "nicht erkannt",
    "manuell": "manuell",
    "ignoriert": "ignoriert",
}
KIND_LABELS = [
    (START, "Neue Stimme"),
    (CONTINUATION, "Folgeseite"),
    (ROSTER, "Besetzungsliste"),
    (IGNORE, "Ignorieren"),
]
TUNING_CHOICES = [""] + sorted(set(TUNINGS.values()), key=["B", "Es", "F", "C", "As", "D", "G"].index)
CLEF_CHOICES = ["", "Violinschlüssel", "Bassschlüssel"]
VOICE_CHOICES = ["", "1", "2", "3", "4", "1+2"]

PageRef = Tuple[int, int]  # (Dokument, Seitenindex)


def normalize_voice(text: str) -> str:
    """"1", "1+2", "1, 2", "1./2." -> "1", "1+2"."""
    voices: List[str] = []
    for digit in re.findall(r"[1-9]", text):
        if digit not in voices:
            voices.append(digit)
    return "+".join(voices)


def canonical_instrument(text: str) -> str:
    """Bekannte Namen in Katalog-Schreibweise übernehmen ("flügelhorn" -> "Flügelhorn")."""
    text = text.strip()
    for name in instrument_names():
        if name.lower() == text.lower():
            return renamed(name)
    return renamed(text)


FILTERS = (("all", "Alle"), ("review", "Zu prüfen"), ("ok", "Erkannt"))
SEARCH_HINT = "Seite suchen …"


class ReviewPanel:
    def __init__(self, parent: tk.Widget, app: "PdfNotesApp") -> None:
        self.app = app
        self.results: List[DocumentResult] = []
        self.analyses: Dict[int, List[PageAnalysis]] = {}
        self.parts: Dict[int, List[Part]] = {}
        self.fitz_docs: Dict[int, object] = {}
        self.doc: int = 0  # angezeigtes Stück
        self.current: Optional[PageRef] = None
        self.photo: Optional[ImageTk.PhotoImage] = None
        self._part_counts: Dict[int, int] = {}
        self._render_job: Optional[str] = None
        self._quiet = False  # unterdrückt <<TreeviewSelect>> beim Neuaufbau der Tabelle
        self._placeholder = True

        self.filter_var = tk.StringVar(value="all")
        self.search_var = tk.StringVar()
        self.preview_mode = tk.StringVar(value="header")
        self.kind_var = tk.StringVar(value=START)
        self.instrument_var = tk.StringVar()
        self.tuning_var = tk.StringVar()
        self.voice_var = tk.StringVar()
        self.solo_var = tk.BooleanVar(value=False)
        self.clef_var = tk.StringVar()
        self.title_var = tk.StringVar()
        self.composer_var = tk.StringVar()
        self.recipients_var = tk.StringVar()
        self.doc_var = tk.StringVar()

        self._build(parent)
        self._update_summary()

    # --- Aufbau ---------------------------------------------------------------

    def _build(self, parent: tk.Widget) -> None:
        self._build_header(parent)
        self._build_bar_summary()

        panes = ttk.PanedWindow(parent, orient="horizontal")
        panes.pack(fill="both", expand=True)

        # Links: Karte mit Filter, Suche und Seitenliste
        left, face = design.card(panes, padding=(0, 0))
        toolbar = ttk.Frame(face, style="Card.TFrame", padding=(12, 10))
        toolbar.pack(fill="x")
        self.chips: Dict[str, ttk.Radiobutton] = {}
        for value, text in FILTERS:
            chip = ttk.Radiobutton(toolbar, text=text, value=value, variable=self.filter_var, style="Chip.Toolbutton",
                                   command=lambda: self.set_filter(self.filter_var.get()), takefocus=False)
            chip.pack(side="left", padx=(0, 6))
            self.chips[value] = chip
        self.search_entry = ttk.Entry(toolbar, textvariable=self.search_var, width=18)
        self.search_entry.pack(side="right")
        self.search_entry.bind("<FocusIn>", self._search_focus_in)
        self.search_entry.bind("<FocusOut>", self._search_focus_out)
        self.search_entry.bind("<Escape>", lambda _e: self._clear_search())
        self._set_placeholder()
        self.search_var.trace_add("write", lambda *_a: self._on_search())
        ttk.Frame(face, style="Line.TFrame", height=1).pack(fill="x")

        body = ttk.Frame(face, style="Card.TFrame")
        body.pack(fill="both", expand=True)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)
        self.tree_frame = ttk.Frame(body, style="Card.TFrame")
        self.tree_frame.grid(row=0, column=0, sticky="nsew")
        self.tree = ttk.Treeview(self.tree_frame, columns=("zuordnung", "art", "sicherheit"), selectmode="browse")
        self.tree.heading("#0", text="Seite", anchor="w")
        self.tree.heading("zuordnung", text="Zuordnung", anchor="w")
        self.tree.heading("art", text="Erkannt über", anchor="w")
        self.tree.heading("sicherheit", text="Sicherheit", anchor="e")
        self.tree.column("#0", width=124, stretch=False)  # "Seite 12 rechts"
        self.tree.column("zuordnung", width=210, minwidth=150)
        self.tree.column("art", width=130, stretch=False)
        self.tree.column("sicherheit", width=92, stretch=False, anchor="e")
        scrollbar = ttk.Scrollbar(self.tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        self.empty = design.EmptyState(body, icon="check", title="", text="")
        self.empty.grid(row=0, column=0, sticky="nsew")
        self.empty.grid_remove()
        self.empty_button = ttk.Button(self.empty, text="Nächstes Stück mit ⚠", style="Primary.TButton",
                                       command=self._goto_next_document_with_review)

        self._style_tree()
        design.on_theme_change(self._on_theme)
        panes.add(left, weight=3)

        # Rechts: Vorschau, Zuordnung, Stück-Informationen
        right = ttk.Frame(panes, style="TFrame", padding=(12, 0, 0, 0))
        preview, pface = design.card(right, padding=(0, 0))
        preview.pack(fill="both", expand=True)
        preview_bar = ttk.Frame(pface, style="Card.TFrame", padding=(12, 8))
        preview_bar.pack(fill="x")
        ttk.Label(preview_bar, text="Vorschau", style="Card.Title.TLabel").pack(side="left", padx=(0, 12))
        ttk.Radiobutton(preview_bar, text="Kopfbereich", value="header", variable=self.preview_mode,
                        style="Card.TRadiobutton", command=self.show_preview).pack(side="left", padx=(0, 10))
        ttk.Radiobutton(preview_bar, text="Ganze Seite", value="full", variable=self.preview_mode,
                        style="Card.TRadiobutton", command=self.show_preview).pack(side="left")
        self.rotate_buttons: List[ttk.Button] = []
        for symbol, delta, text in (("↻", 90, "Seite 90° nach rechts drehen"),
                                    ("↺", -90, "Seite 90° nach links drehen")):
            button = ttk.Button(preview_bar, text=symbol, style="Icon.TButton", width=2, cursor="hand2",
                                takefocus=False, command=lambda delta=delta: self.rotate_page(delta))
            button.pack(side="right", padx=(0, 4))
            design.Tooltip(button, lambda text=text: self._rotate_hint(text))
            self.rotate_buttons.insert(0, button)
        self.preview_label = ttk.Label(preview_bar, style="Card.Small.TLabel")
        self.preview_label.pack(side="right", padx=(0, 6))  # nach den Knöpfen: schrumpft zuerst
        self.canvas = tk.Canvas(pface, highlightthickness=0, borderwidth=0, height=100)
        design.register(self.canvas, background="preview_bg")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _e: self._schedule_render())
        self._build_editor(right)
        self._build_info(right)
        panes.add(right, weight=2)
        self._panes = panes
        self._sash_set = False
        panes.bind("<Configure>", self._place_sash)
        parent.bind("<Map>", lambda _e: self._update_recipients(), add="+")
        self.editor.bind_all("<Return>", self._on_return, add="+")
        self._set_editor_enabled(False)

    def _build_header(self, parent: tk.Widget) -> None:
        """Kopf: Stücktitel, Kurzbefund und Blättern zwischen den Stücken."""
        header = ttk.Frame(parent, style="TFrame")
        header.pack(fill="x", pady=(0, 14))
        nav = ttk.Frame(header, style="TFrame")
        nav.pack(side="right")
        self.next_doc_button = ttk.Button(nav, text="›", width=3, command=lambda: self._step_document(1))
        self.next_doc_button.pack(side="right", padx=(6, 0))
        self.doc_box = ttk.Combobox(nav, textvariable=self.doc_var, state="readonly", width=30)
        self.doc_box.pack(side="right")
        self.doc_box.bind("<<ComboboxSelected>>", self._on_doc_picked)
        self.doc_count = ttk.Label(nav, style="Muted.TLabel")
        self.doc_count.pack(side="right", padx=10)
        self.prev_doc_button = ttk.Button(nav, text="‹", width=3, command=lambda: self._step_document(-1))
        self.prev_doc_button.pack(side="right", padx=(0, 0))

        info = ttk.Frame(header, style="TFrame")
        info.pack(side="left", fill="x", expand=True)
        self.title_label = ttk.Label(info, text="Prüfen", style="TLabel", font=design.FONTS["display"])
        self.title_label.pack(anchor="w")
        sub = ttk.Frame(info, style="TFrame")
        sub.pack(anchor="w", pady=(2, 0))
        self.sub_label = ttk.Label(sub, style="Muted.TLabel")
        self.sub_label.pack(side="left")
        self.sub_state = ttk.Label(sub, style="Warn.TLabel")
        self.sub_state.pack(side="left")

    def _build_bar_summary(self) -> None:
        """Mitte der Aktionsleiste: offene Seiten (klickbar) bzw. „Alles geprüft“."""
        frame = self.app.bar_summary(2)
        self.bar_warn = ttk.Button(frame, style="Bar.WarnLink.TButton", cursor="hand2", takefocus=False,
                                   command=lambda: self.app.goto_review("review"))
        self.bar_ok = ttk.Label(frame, text="✓ Alles geprüft", style="Bar.Ok.TLabel")
        self.bar_manual = ttk.Label(frame, style="Bar.Muted.TLabel")

    def _place_sash(self, event) -> None:
        """Beim ersten Layout die rechte Spalte auf ca. 540 px setzen, der Rest gehört der Seitenliste."""
        if self._sash_set or event.width < 600:
            return
        self._sash_set = True
        try:
            self._panes.sashpos(0, max(420, event.width - 540))
        except tk.TclError:
            pass

    def _build_editor(self, parent: tk.Widget) -> None:
        outer, self.editor = design.card(parent)
        outer.pack(fill="x", pady=(12, 0))
        head = ttk.Frame(self.editor, style="Card.TFrame")
        head.pack(fill="x", pady=(0, 6))
        self.editor_title = ttk.Label(head, text="Seite zuordnen", style="Card.Title.TLabel")
        self.editor_title.pack(side="left")
        ttk.Button(head, text="Automatik wiederherstellen", style="Card.Link.TButton",
                   command=self.reset_page).pack(side="right")

        kinds = ttk.Frame(self.editor, style="Card.TFrame")
        kinds.pack(fill="x")
        for value, text in KIND_LABELS:
            ttk.Radiobutton(kinds, text=text, value=value, variable=self.kind_var, style="Card.TRadiobutton",
                            command=self._update_field_state).pack(side="left", padx=(0, 12))

        self.fields = ttk.Frame(self.editor, style="Card.TFrame")
        self.fields.pack(fill="x", pady=(8, 0))
        self.fields.columnconfigure(0, weight=1)
        small = "Card.Small.TLabel"
        ttk.Label(self.fields, text="Instrument", style=small).grid(row=0, column=0, sticky="w")
        self.instrument_box = ttk.Combobox(self.fields, textvariable=self.instrument_var,
                                           values=instrument_names(), width=14)
        self.instrument_box.grid(row=1, column=0, sticky="we", padx=(0, 8))
        ttk.Label(self.fields, text="Stimmung", style=small).grid(row=0, column=1, sticky="w")
        ttk.Combobox(self.fields, textvariable=self.tuning_var, values=TUNING_CHOICES, width=4,
                     state="readonly").grid(row=1, column=1, padx=(0, 8))
        ttk.Label(self.fields, text="Stimme", style=small).grid(row=0, column=2, sticky="w")
        self.voice_box = ttk.Combobox(self.fields, textvariable=self.voice_var, values=VOICE_CHOICES, width=5)
        self.voice_box.grid(row=1, column=2, sticky="w", padx=(0, 8))
        ttk.Label(self.fields, text="Schlüssel", style=small).grid(row=0, column=3, sticky="w")
        ttk.Combobox(self.fields, textvariable=self.clef_var, values=CLEF_CHOICES, width=13,
                     state="readonly").grid(row=1, column=3, padx=(0, 8))
        ttk.Checkbutton(self.fields, text="Solo", variable=self.solo_var,
                        style="Card.TCheckbutton").grid(row=1, column=4)

        self.ocr_text = tk.Text(self.editor, height=2, wrap="word", relief="flat", borderwidth=0,
                                highlightthickness=0, padx=10, pady=6, font=design.FONTS["mono"])
        design.register(self.ocr_text, background="surface2", foreground="ink", insertbackground="ink",
                        selectbackground="sel", selectforeground="ink")
        self.ocr_text.pack(fill="x", pady=(10, 0))

        self.recipients_label = ttk.Label(self.editor, textvariable=self.recipients_var, style="Card.Small.TLabel",
                                          wraplength=480, justify="left")
        self.recipients_label.pack(fill="x", pady=(8, 0))

        buttons = ttk.Frame(self.editor, style="Card.TFrame")
        buttons.pack(fill="x", pady=(10, 0))
        self.next_apply_button = ttk.Button(buttons, text="Übernehmen und nächste ⚠", style="Primary.TButton",
                                            command=lambda: self.apply(go_next=True))
        self.apply_button = ttk.Button(buttons, text="Übernehmen", command=self.apply)
        self.next_apply_button.pack(side="left", padx=(0, 8))
        self.apply_button.pack(side="left")

    def _build_info(self, parent: tk.Widget) -> None:
        """Karte „Stück-Informationen“: Titel und Komponist des angezeigten Stücks."""
        outer, info = design.card(parent, padding=(14, 10))
        outer.pack(fill="x", pady=(12, 0))
        ttk.Label(info, text="Stück-Informationen", style="Card.Title.TLabel").grid(row=0, column=0, columnspan=3,
                                                                                    sticky="w", pady=(0, 6))
        info.columnconfigure(1, weight=1)
        self.info_entries = []
        for row, (text, var) in enumerate((("Titel", self.title_var), ("Komponist", self.composer_var)), start=1):
            ttk.Label(info, text=text, style="Card.TLabel").grid(row=row, column=0, sticky="w", pady=2)
            entry = ttk.Entry(info, textvariable=var)
            entry.grid(row=row, column=1, sticky="we", padx=(12, 0), pady=2)
            entry.bind("<Return>", lambda _e: self.apply_title())
            self.info_entries.append(entry)
        self.info_button = ttk.Button(info, text="Übernehmen", command=self.apply_title)
        self.info_button.grid(row=1, column=2, rowspan=2, padx=(10, 0))

    # --- Farben ---------------------------------------------------------------

    def _style_tree(self) -> None:
        c = design.colors()
        self.tree.tag_configure("review", background=c["accent_tint"], foreground=c["ink"])
        self.tree.tag_configure("ignored", background=c["surface"], foreground=c["faint"])
        self.tree.tag_configure("manual", background=c["surface"], foreground=c["ok"])
        style = ttk.Style()
        surface, line, accent = c["surface"], c["line_strong"], c["accent"]
        style.configure("Chip.Toolbutton", background=surface, foreground=c["ink"], font=design.FONTS["body"],
                        padding=(12, 5), relief="flat", borderwidth=1, bordercolor=line, lightcolor=surface,
                        darkcolor=surface, focuscolor=surface)
        style.map("Chip.Toolbutton",
                  background=[("selected", c["accent_tint"]), ("active", c["surface2"])],
                  foreground=[("selected", c["ink"])], font=[("selected", design.FONTS["semibold"])],
                  bordercolor=[("selected", accent)], lightcolor=[("selected", c["accent_tint"])],
                  darkcolor=[("selected", c["accent_tint"])], relief=[("selected", "flat"), ("pressed", "flat")])
        head, brass = c["head"], c["brass"]
        style.configure("Bar.WarnLink.TButton", background=head, foreground=brass, font=design.FONTS["body"],
                        relief="flat", borderwidth=0, padding=(0, 2), focuscolor=head, bordercolor=head,
                        lightcolor=head, darkcolor=head)
        style.map("Bar.WarnLink.TButton", background=[("active", head), ("pressed", head)],
                  foreground=[("active", brass)], font=[("active", design.FONTS["link"])])
        self.title_label.configure(font=design.FONTS["display"])
        self._set_placeholder_color()

    def _on_theme(self) -> None:
        self._style_tree()
        self.show_preview()

    # --- Suche ----------------------------------------------------------------

    def _set_placeholder_color(self) -> None:
        c = design.colors()
        self.search_entry.configure(foreground=c["faint"] if self._placeholder else c["ink"])

    def _set_placeholder(self) -> None:
        if self.search_var.get():
            return
        self._placeholder = True
        self.search_var.set(SEARCH_HINT)
        self._set_placeholder_color()

    def _search_focus_in(self, _event=None) -> None:
        if self._placeholder:
            self._placeholder = False
            self.search_var.set("")
            self._set_placeholder_color()

    def _search_focus_out(self, _event=None) -> None:
        if not self._placeholder and not self.search_var.get():
            self._set_placeholder()

    def _clear_search(self) -> None:
        self.search_var.set("")
        self.tree.focus_set()

    def _query(self) -> str:
        return "" if self._placeholder else self.search_var.get().strip().lower()

    def _on_search(self) -> None:
        if self._placeholder and self.search_var.get() == SEARCH_HINT:
            return
        if self.results:
            self._render_table(select="first")

    # --- Daten laden und anzeigen ---------------------------------------------

    def load(self, results: List[DocumentResult]) -> None:
        self.close_documents()
        self.results = results
        self.current = None
        self.doc = 0
        self.filter_var.set("all")
        self._placeholder = False
        self.search_var.set("")
        self._set_placeholder()
        self.refresh_all()
        if not self.select_next_review(start=None):
            self._select_first_page()

    def reset(self) -> None:
        """Leert die Ansicht für eine neue Analyse (danach kommen die Stücke einzeln über ``add_result``)."""
        self.close_documents()
        self.results = []
        self.analyses.clear()
        self.parts.clear()
        self._part_counts.clear()
        self.current = None
        self.doc = 0
        self._quiet = True
        try:
            self.tree.delete(*self.tree.get_children())
        finally:
            self._quiet = False
        self.filter_var.set("all")
        self._placeholder = False
        self.search_var.set("")
        self._set_placeholder()
        self._render_all()
        self._apply_selection()
        self._update_summary()

    def add_result(self, result: DocumentResult) -> int:
        """Hängt ein fertig analysiertes Stück an (während die Analyse weiterläuft) und gibt seinen Index zurück.

        Anders als ``load`` bleiben Auswahl, Filter, Suche, angezeigtes Stück und Vorschau unverändert;
        nur das allererste Stück wird wie bei ``load`` angezeigt. Nur im Tk-Thread aufrufen.
        """
        first = not self.results
        self.results.append(result)
        d = len(self.results) - 1
        self._analyze(d)
        if first:
            self.doc = 0
            self._render_all()
            if not self.select_next_review(start=None):
                self._select_first_page()
        else:
            self._render_header()  # Zähler, Stückliste; die Tabelle des angezeigten Stücks bleibt, wie sie ist
            self.refresh_empty_hint()
        self._update_summary()
        return d

    def refresh_empty_hint(self) -> None:
        """Hinweis „nichts zu prüfen“ neu aufbauen (neues Stück da, Analyse fertig); die Seitenliste bleibt unberührt."""
        if self.results and self.empty.winfo_manager():
            self._render_table(select="keep")

    def close_documents(self) -> None:
        with FITZ_LOCK:
            for document in self.fitz_docs.values():
                document.close()
            self.fitz_docs.clear()

    def refresh_all(self) -> None:
        for d in range(len(self.results)):
            self._analyze(d)
        self.doc = min(self.doc, max(0, len(self.results) - 1))
        self._render_all()
        self._update_summary()

    def _analyze(self, d: int) -> None:
        analyses, parts = self.results[d].assemble()
        self.analyses[d] = analyses
        self.parts[d] = parts
        self._part_counts[d] = sum(p.kind == "part" for p in parts)

    def _refresh_document(self, d: int) -> None:
        self._analyze(d)
        self._render_all(select=None)

    def _doc_review(self, d: int) -> int:
        return sum(a.needs_review for a in self.analyses.get(d, ()))

    def _render_all(self, select: Optional[str] = "keep") -> None:
        """Kopf, Stückliste und Tabelle für das angezeigte Stück neu aufbauen."""
        self._render_header()
        self._render_table(select=select)

    def _render_header(self) -> None:
        total = len(self.results)
        if not total:
            self.title_label.configure(text="Prüfen")
            self.sub_label.configure(text="Noch keine Analyse. Wähle in Schritt 1 Noten aus und starte die Analyse.")
            self.sub_state.configure(text="")
            self.doc_count.configure(text="")
            for widget in (self.prev_doc_button, self.next_doc_button, self.doc_box):
                widget.pack_forget()
            return
        d = self.doc
        result = self.results[d]
        review = self._doc_review(d)
        parts, pages = self._part_counts.get(d, 0), len(result.scans)
        self.title_label.configure(text=result.title)
        self.sub_label.configure(text=f"{parts} {'Stimme' if parts == 1 else 'Stimmen'} · "
                                      f"{pages} {'Seite' if pages == 1 else 'Seiten'} · ")
        if review:
            self.sub_state.configure(text=f"⚠ {review} {'Seite' if review == 1 else 'Seiten'} zu prüfen",
                                     style="Warn.TLabel")
        else:
            self.sub_state.configure(text="✓ nichts zu prüfen", style="Ok.TLabel")
        self.doc_count.configure(text=f"Stück {d + 1} von {total}")
        values = [f"{'⚠' if self._doc_review(i) else '✓'} {r.title}" for i, r in enumerate(self.results)]
        self.doc_box.configure(values=values)
        self.doc_var.set(values[d])
        if total > 1:
            if not self.doc_box.winfo_ismapped():
                self.next_doc_button.pack(side="right", padx=(6, 0))
                self.doc_box.pack(side="right")
                self.doc_count.pack_forget()
                self.doc_count.pack(side="right", padx=10)
                self.prev_doc_button.pack_forget()
                self.prev_doc_button.pack(side="right")
            self.prev_doc_button.configure(state="normal" if d > 0 else "disabled")
            self.next_doc_button.configure(state="normal" if d < total - 1 else "disabled")
        else:
            for widget in (self.prev_doc_button, self.next_doc_button, self.doc_box):
                widget.pack_forget()
        if not self._info_focus():
            self.title_var.set(result.title)
            self.composer_var.set(result.composer)
        counts = {"all": pages, "review": review, "ok": pages - review}
        for value, text in FILTERS:
            self.chips[value].configure(text=f"{text} ({counts[value]})")

    def _info_focus(self) -> bool:
        try:
            return self.app.root.focus_get() in self.info_entries
        except KeyError:  # Popdown-Fenster einer Combobox
            return False

    def _page_visible(self, analysis: PageAnalysis, i: int) -> bool:
        mode = self.filter_var.get()
        if mode == "review" and not analysis.needs_review:
            return False
        if mode == "ok" and analysis.needs_review:
            return False
        query = self._query()
        if not query:
            return True
        scan_name = self._display_name(self.doc, analysis).lower()
        return query in f"seite {analysis.page_label}".lower() or query in scan_name or query == str(analysis.page_number)

    def _display_name(self, d: int, analysis: PageAnalysis) -> str:
        if analysis.source == "ignoriert":
            return "— ignoriert —"
        prefix = f"{self.results[d].title} - "
        name = analysis.output_name
        name = name[len(prefix):] if name.startswith(prefix) else name
        return f"↳ {name}" if analysis.source == "folgeseite" else name

    def _render_table(self, select: Optional[str] = "keep") -> None:
        """Tabelle des angezeigten Stücks aufbauen. ``select``: "keep" (Auswahl behalten, sonst erste Zeile),
        "first" (erste Zeile) oder None (nichts auswählen, Auswahl steht dann in ``current``)."""
        if not self.results:
            self._show_empty("file", "Noch keine Analyse", "Wähle in Schritt 1 Noten aus und starte die Analyse.")
            return
        d = self.doc
        analyses = self.analyses.get(d, [])
        previous = self.current
        self._quiet = True
        try:
            self.tree.delete(*self.tree.get_children())
            shown = 0
            for i, analysis in enumerate(analyses):
                if not self._page_visible(analysis, i):
                    continue
                shown += 1
                if analysis.source == "ignoriert":
                    tags = ("ignored",)
                else:
                    tags = ("review",) if analysis.needs_review else ("manual",) if analysis.manual else ()
                source = SOURCE_LABELS.get(analysis.source, analysis.source)
                if analysis.copy_number > 1 and analysis.source != "folgeseite":
                    source += " · Kopie"
                certainty = "manuell" if analysis.manual else f"{analysis.confidence:.0%}"
                marker = "⚠" if analysis.needs_review else "✓"
                self.tree.insert("", "end", iid=f"p{d}:{i}", text=f"Seite {analysis.page_label}",
                                 values=(self._display_name(d, analysis), source, f"{marker} {certainty}"), tags=tags)
        finally:
            self._quiet = False
        if shown:
            self.empty.grid_remove()
            self.tree_frame.grid()
        elif self.filter_var.get() == "review" and not self._query():
            others = any(self._doc_review(o) for o in range(len(self.results)) if o != d)
            if others:
                text = "Alle Seiten wurden erkannt oder bestätigt."
            elif getattr(self.app, "analyzing", False):
                text = "Bisher ist nichts zu prüfen. Die übrigen Stücke werden noch analysiert …"
            else:
                text = "Alle Seiten aller Stücke wurden erkannt oder bestätigt."
            self._show_empty("check", "In diesem Stück ist nichts zu prüfen", text, button=others)
        else:
            self._show_empty("file", "Keine Seite gefunden", "Passe die Suche an oder zeige wieder alle Seiten.")
        target: Optional[str] = None
        if select == "keep" and previous and previous[0] == d and self.tree.exists(f"p{d}:{previous[1]}"):
            target = f"p{d}:{previous[1]}"
        elif select in ("keep", "first") and shown:
            target = self.tree.get_children()[0]
        if select is None and previous and previous[0] == d and self.tree.exists(f"p{d}:{previous[1]}"):
            target = f"p{d}:{previous[1]}"
        self._quiet = True
        try:
            if target:
                self.tree.selection_set(target)
                self.tree.focus(target)
                self.tree.see(target)
        finally:
            self._quiet = False
        self._apply_selection()

    def _show_empty(self, icon: str, title: str, text: str, button: bool = False) -> None:
        self.empty.icon, self.empty.title, self.empty.text = icon, title, text
        self.tree_frame.grid_remove()
        self.empty.grid()
        self.empty.redraw()
        if button:
            self.empty_button.place(relx=0.5, rely=0.5, y=82, anchor="n")
        else:
            self.empty_button.place_forget()

    def _update_summary(self) -> None:
        for widget in (self.bar_warn, self.bar_ok, self.bar_manual):
            widget.pack_forget()
        if not self.results:
            self.app.set_step_action(2, "Weiter zum Export →", lambda: self.app.show_step(3), filled=False,
                                     enabled=False)
            return
        analyzing = getattr(self.app, "analyzing", False)
        review = self.review_count()
        manual = sum(a.manual for analyses in self.analyses.values() for a in analyses)
        if review:
            self.bar_warn.configure(text=f"⚠ {review} {'Seite' if review == 1 else 'Seiten'} zu prüfen")
            self.bar_warn.pack(side="left")
        else:
            self.bar_ok.pack(side="left")
        if manual:
            self.bar_manual.configure(text=f"·  ✎ {manual} manuell zugeordnet")
            self.bar_manual.pack(side="left", padx=(12, 0))
        if analyzing:  # Export erst, wenn alle Stücke analysiert sind
            self.app.set_step_action(2, "Analyse läuft …", lambda: self.app.show_step(3), filled=False,
                                     enabled=False)
            return
        self.app.set_step_action(2, "Weiter zum Export →", lambda: self.app.show_step(3), filled=not review,
                                 enabled=True)

    def review_count(self) -> int:
        return sum(a.needs_review for analyses in self.analyses.values() for a in analyses)

    # --- Auswahl und Navigation ----------------------------------------------

    def _on_select(self, _event=None) -> None:
        if not self._quiet:
            self._apply_selection()

    def _apply_selection(self) -> None:
        selection = self.tree.selection()
        if not selection:
            self.current = None
            self._set_editor_enabled(False)
            self.ocr_text.configure(state="normal")
            self.ocr_text.delete("1.0", tk.END)
            self.ocr_text.configure(state="disabled")
            self.recipients_var.set("")
            self.kind_var.set(START)
            for var in (self.instrument_var, self.tuning_var, self.voice_var, self.clef_var):
                var.set("")
            self.solo_var.set(False)
            self.show_preview()
            return
        d, i = (int(x) for x in selection[0][1:].split(":"))
        self.current = (d, i)
        self._load_editor(d, i)
        self.show_preview()

    def _select(self, ref: PageRef) -> None:
        """Seite auswählen; wechselt bei Bedarf das Stück und lockert Filter/Suche, wenn die Zeile verborgen wäre."""
        d, i = ref
        if d != self.doc:
            self.doc = d
            self._render_all(select=None)
        if not self.tree.exists(f"p{d}:{i}"):
            if self.filter_var.get() == "ok":
                self.filter_var.set("review")
            if not self._page_visible(self.analyses[d][i], i):
                self.filter_var.set("all")
            if not self._page_visible(self.analyses[d][i], i):
                self._placeholder = False
                self.search_var.set("")
                self._set_placeholder()
            self._render_table(select=None)
        iid = f"p{d}:{i}"
        if self.tree.exists(iid):
            self._quiet = True
            try:
                self.tree.selection_set(iid)
                self.tree.focus(iid)
                self.tree.see(iid)
            finally:
                self._quiet = False
            self._apply_selection()

    def set_filter(self, mode: str) -> None:
        """"all" | "review" | "ok": zeigt alle, nur zu prüfende oder nur erkannte Seiten des Stücks."""
        if mode not in ("all", "review", "ok"):
            mode = "all"
        self.filter_var.set(mode)
        if self.results:
            self._render_table(select="keep")

    def show_document(self, d: Optional[int]) -> None:
        """Zeigt Stück ``d`` und wählt dessen erste offene Seite (sonst die erste sichtbare)."""
        if not self.results or d is None or not 0 <= d < len(self.results):
            return
        self.current = None
        self.doc = d
        self._render_all(select="first")
        for i, analysis in enumerate(self.analyses[d]):
            if analysis.needs_review and self.tree.exists(f"p{d}:{i}"):
                self._select((d, i))
                break

    def select_document(self, d: int) -> None:
        """Alias für ``show_document`` (Sprünge aus dem Prüfbericht)."""
        self.show_document(d)

    def _on_doc_picked(self, _event=None) -> None:
        index = self.doc_box.current()
        if index >= 0 and index != self.doc:
            self.show_document(index)

    def _step_document(self, delta: int) -> None:
        target = self.doc + delta
        if 0 <= target < len(self.results):
            self.show_document(target)

    def _goto_next_document_with_review(self) -> None:
        self.select_next_review(start=(self.doc, len(self.results[self.doc].scans) - 1))

    def _select_first_page(self) -> None:
        children = self.tree.get_children()
        if children:
            self._select(tuple(int(x) for x in children[0][1:].split(":")))  # type: ignore[arg-type]

    def select_next_review(self, start: Optional[PageRef] = "current") -> bool:  # type: ignore[assignment]
        """Springt zur nächsten Seite mit ⚠ (nach ``start``; ``None`` = von vorn)."""
        if start == "current":
            start = self.current
        refs = [(d, i) for d in range(len(self.results)) for i in range(len(self.results[d].scans))]
        if start in refs:
            position = refs.index(start) + 1
            refs = refs[position:] + refs[:position]
        for d, i in refs:
            if self.analyses[d][i].needs_review:
                self._select((d, i))
                return True
        return False

    # --- Formular -------------------------------------------------------------

    def _set_editor_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for child in self.editor.winfo_children():
            self._set_state(child, state)
        if enabled:
            self._update_field_state()
        if self.current:
            scan = self.results[self.current[0]].scans[self.current[1]]
            title = f"Seite {scan.page_label} zuordnen"
            where = f"Seite {scan.page_label}"
        else:
            title, where = "Seite zuordnen", ""
        self.editor_title.configure(text=title)
        self.preview_label.configure(text=where)
        self._update_rotate_buttons()

    def _rotatable(self) -> bool:
        return bool(self.current) and not self.app.busy and not getattr(self.app, "analyzing", False) and \
            can_rotate(self.results[self.current[0]].scans[self.current[1]])

    def _update_rotate_buttons(self) -> None:
        state = "normal" if self._rotatable() else "disabled"
        for button in self.rotate_buttons:
            button.configure(state=state)

    def _rotate_hint(self, text: str) -> Optional[str]:
        if self.current and getattr(self.app, "analyzing", False):
            return "Nach der Analyse möglich"
        if self.current and not can_rotate(self.results[self.current[0]].scans[self.current[1]]):
            return "Bereiche einer geteilten Seite lassen sich nicht drehen"
        return f"{text} und neu lesen" if self.current else None

    # --- Drehen ---------------------------------------------------------------

    def rotate_page(self, delta: int) -> None:
        """Ganze Seite drehen und im Hintergrund neu lesen; die Drehung wird als Korrektur gemerkt."""
        if not self._rotatable():
            return
        d, i = self.current
        result = self.results[d]
        scan = result.scans[i]
        angle = (scan.rotation + delta) % 360
        self.app.set_busy(True)
        self._update_rotate_buttons()
        self.app.set_progress(None, indeterminate=True)
        self.app.status_text.set(f"Seite {scan.page_label} wird gedreht und neu gelesen …")

        def work() -> None:
            try:
                document = open_document(result.source)
                try:
                    new_scan = read_page_rotated(document, scan, angle)
                finally:
                    document.close()
            except Exception as exc:  # pragma: no cover - UI path
                self.app.post(lambda: self._rotation_done(d, i, result, None, str(exc)))
                return
            self.app.post(lambda: self._rotation_done(d, i, result, new_scan))

        threading.Thread(target=work, daemon=True).start()

    def _rotation_done(self, d: int, i: int, result: DocumentResult, scan: Optional[PageScan],
                       error: str = "") -> None:
        self.app.set_progress(None)
        if scan is None or d >= len(self.results) or self.results[d] is not result:
            self.app.set_busy(False)
            self._update_rotate_buttons()
            if error:
                self.app.status_text.set(f"Drehen fehlgeschlagen: {error}")
            return
        replace_scan(result, i, scan)
        self.app.memory.remember_rotation(result, scan.page_index, scan.rotation)
        self._refresh_document(d)
        self._update_summary()
        if hasattr(self.app, "update_steps"):
            self.app.update_steps()
        self.app.set_busy(False)
        self._select((d, i))
        analysis = self.analyses[d][i]
        found = f"erkannt: {self._display_name(d, analysis)}" if not analysis.needs_review else "bitte zuordnen"
        self.app.status_text.set(f"Seite {scan.page_label} gedreht, {found}")

    def _set_state(self, widget: tk.Widget, state: str) -> None:
        if isinstance(widget, (tk.Frame, ttk.Frame)):
            for child in widget.winfo_children():
                self._set_state(child, state)
            return
        if isinstance(widget, (ttk.Label, tk.Text)):
            return
        try:
            if isinstance(widget, ttk.Combobox):
                readonly = widget not in (self.instrument_box, self.voice_box)
                widget.configure(state=("readonly" if readonly else "normal") if state == "normal" else "disabled")
            else:
                widget.configure(state=state)
        except tk.TclError:
            pass

    def _update_field_state(self) -> None:
        enabled = self.kind_var.get() == START
        for child in self.fields.winfo_children():
            self._set_state(child, "normal" if enabled else "disabled")

    def _load_editor(self, d: int, i: int) -> None:
        result = self.results[d]
        decision = result.decisions[i]
        label = decision.label if decision.kind == START else None
        if decision.kind == START and label is None:
            label = result.scans[i].label  # Vorschlag, falls die Automatik etwas Unsicheres gefunden hat
        self.kind_var.set(decision.kind)
        self.instrument_var.set(label.instrument if label else "")
        self.tuning_var.set(label.tuning if label else "")
        self.voice_var.set(label.voice if label else "")
        self.solo_var.set(label.solo if label else False)
        self.clef_var.set(label.clef if label else "")
        self._set_editor_enabled(True)
        self.ocr_text.configure(state="normal")
        self.ocr_text.delete("1.0", tk.END)
        header = result.scans[i].header
        lines = [p.text for p in header.phrases if p.conf >= 40 and p.letters >= 3]
        self.ocr_text.insert("1.0", " · ".join(lines[:12]) or "(kein Text im Kopfbereich erkannt)")
        self.ocr_text.configure(state="disabled")
        self._update_recipients()

    def _update_recipients(self) -> None:
        """„Diese Stimme bekommt: …“ aus der Besetzung (gleiche Zuordnung wie beim Export)."""
        if not self.current:
            self.recipients_var.set("")
            return
        d, i = self.current
        result = self.results[d]
        parts = self.parts.get(d) or result.assemble()[1]
        part = next((p for p in parts if i in p.pages), None)
        band = getattr(self.app, "band", None)
        musicians = band.musicians() if band is not None else []
        if result.decisions[i].kind == IGNORE:
            text = "Diese Seite wird nicht exportiert."
        elif part is None or part.kind == "roster":
            text = "Besetzungsliste: gehört zu keiner Stimme."
        elif part.kind == "unknown" or part.label is None:
            text = "Stimme unbekannt: geht an niemanden."
        elif part.copy_number > 1:
            text = "Kopie einer Stimme: wird keinem Musiker zugeordnet."
        elif not musicians:
            text = "Noch keine Besetzung angelegt."
        else:
            names: List[str] = []
            for m in musicians:
                if select_part(result, m.spec, parts) is part and m.name not in names:
                    names.append(m.name)
            text = f"Diese Stimme bekommt: {', '.join(names)}" if names else                 "Diese Stimme bekommt: niemand aus der Besetzung"
        self.recipients_var.set(text)

    def _on_return(self, event) -> None:
        # Enter im Formular übernimmt; in anderen Fenstern/Widgets nichts tun.
        if self.current and str(event.widget).startswith(str(self.editor)):
            self.apply(go_next=True)

    def apply(self, go_next: bool = False) -> None:
        if not self.current:
            return
        d, i = self.current
        kind = self.kind_var.get()
        if kind == START:
            instrument = canonical_instrument(self.instrument_var.get())
            if not instrument:
                messagebox.showwarning("Instrument fehlt", "Bitte ein Instrument auswählen oder eingeben.")
                return
            label = PartLabel(instrument, normalize_voice(self.voice_var.get()), self.tuning_var.get(),
                              1.0, "manuell", self.clef_var.get(), self.solo_var.get())
            decision = PageDecision.manual_start(label)
        else:
            if kind == CONTINUATION and i == 0:
                messagebox.showwarning("Keine vorherige Seite", "Die erste Seite kann keine Folgeseite sein.")
                return
            decision = PageDecision.manual_kind(kind)
        self.results[d].decisions[i] = decision
        learned = self.app.memory.remember_decision(self.results[d], i, decision)
        if learned:
            self.app.status_text.set(f"Gelernt: „{learned}“ bedeutet {decision.label.instrument}")
        self._after_change(d, i, go_next)

    def reset_page(self) -> None:
        if not self.current:
            return
        from .core import classify_pages

        d, i = self.current
        result = self.results[d]
        result.decisions[i] = classify_pages(result.scans, result.title)[i]
        self.app.memory.forget_decision(result, i)
        self._after_change(d, i, go_next=False)

    def apply_title(self) -> None:
        """Titel (merkt sich die Korrektur) und Komponist des angezeigten Stücks übernehmen."""
        if not self.results:
            return
        d = self.doc
        result = self.results[d]
        title = self.title_var.get().strip()
        composer = self.composer_var.get().strip()
        if title and title != result.title:
            result.title = title
            self.app.memory.remember_title(result, title)
        result.composer = composer
        self._after_change(d, self.current[1] if self.current and self.current[0] == d else 0, go_next=False)

    def _after_change(self, d: int, i: int, go_next: bool) -> None:
        self._refresh_document(d)
        self._update_summary()
        if hasattr(self.app, "update_steps"):
            self.app.update_steps()
        if go_next and self.select_next_review((d, i)):
            return
        if self.tree.exists(f"p{d}:{i}"):
            self._select((d, i))
        else:
            self.current = None
            self._set_editor_enabled(False)

    # --- Vorschau -------------------------------------------------------------

    def _schedule_render(self) -> None:
        if self._render_job:
            self.canvas.after_cancel(self._render_job)
        self._render_job = self.canvas.after(150, self.show_preview)

    def _document(self, d: int):
        if d not in self.fitz_docs:
            self.fitz_docs[d] = open_document(self.results[d].source)
        return self.fitz_docs[d]

    def show_preview(self) -> None:
        self._render_job = None
        self.canvas.delete("all")
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        muted = design.colors()["muted"]
        if not self.current or width < 20 or height < 20:
            self.canvas.create_text(width // 2, height // 2, text="Seite auswählen", fill=muted,
                                    font=design.FONTS["body"])
            return
        if self.app.busy:  # Export/Drehen arbeiten ohne FITZ_LOCK; die Analyse dagegen teilt sie sich mit der Vorschau
            self.canvas.create_text(width // 2, height // 2, text="Bitte warten …", fill=muted,
                                    font=design.FONTS["body"])
            return
        import fitz  # type: ignore

        d, i = self.current
        scan = self.results[d].scans[i]
        document = self._document(d)
        with FITZ_LOCK:  # PyMuPDF ist nicht threadsicher; gesperrt wird nur Seite laden und rendern
            image = self._render_page(fitz, document[scan.page_index], scan, width, height)
        self.photo = ImageTk.PhotoImage(image)
        self.canvas.create_image(width // 2, height // 2, image=self.photo, anchor="center")

    def _render_page(self, fitz, page, scan: PageScan, width: int, height: int) -> Image.Image:
        header_only = self.preview_mode.get() == "header"
        if scan.rotation:
            # Gedreht eingescannte Seite: aufrecht rendern, Kopfbereich danach abschneiden.
            view_w, view_h = (page.rect.height, page.rect.width) if scan.rotation % 180 else page.rect[2:]
            visible_h = view_h * (HEADER_FRACTION if header_only else 1.0)
            zoom = min((width - 8) / view_w, (height - 8) / visible_h)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom).prerotate(scan.rotation),
                                  colorspace=fitz.csRGB, alpha=False)
            image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
            if header_only:
                image = image.crop((0, 0, image.width, round(image.height * HEADER_FRACTION)))
        else:
            clip = fitz.Rect(scan.clip) if scan.clip else page.rect  # Seitenbereich bei mehreren Stimmen
            if header_only:
                fraction = REGION_HEADER_FRACTION if scan.clip else HEADER_FRACTION
                clip = fitz.Rect(clip.x0, clip.y0, clip.x1, clip.y0 + clip.height * fraction)
            zoom = min((width - 8) / clip.width, (height - 8) / clip.height)
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=clip, colorspace=fitz.csRGB, alpha=False)
            image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        return image
