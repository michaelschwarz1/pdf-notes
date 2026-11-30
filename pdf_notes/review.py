"""Prüfansicht: Seitenliste, Vorschau und manuelle Zuordnung vor dem Export."""

from __future__ import annotations

import re
import tkinter as tk
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from PIL import Image, ImageTk

from .sources import open_document

from .core import (
    CONTINUATION, HEADER_FRACTION, IGNORE, REGION_HEADER_FRACTION, ROSTER, START, DocumentResult, PageAnalysis,
    PageDecision,
)
from .instruments import TUNINGS, PartLabel, instrument_names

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
    (CONTINUATION, "Folgeseite der vorherigen Stimme"),
    (ROSTER, "Besetzungsliste"),
    (IGNORE, "Seite ignorieren"),
]
TUNING_CHOICES = [""] + sorted(set(TUNINGS.values()), key=["B", "Es", "F", "C", "As", "D", "G"].index)
CLEF_CHOICES = ["", "Violinschlüssel", "Bassschlüssel"]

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
            return name
    return text


class ReviewPanel:
    def __init__(self, parent: tk.Widget, app: "PdfNotesApp") -> None:
        self.app = app
        self.results: List[DocumentResult] = []
        self.analyses: Dict[int, List[PageAnalysis]] = {}
        self.fitz_docs: Dict[int, object] = {}
        self.current: Optional[PageRef] = None
        self.photo: Optional[ImageTk.PhotoImage] = None
        self._render_job: Optional[str] = None

        self.only_review = tk.BooleanVar(value=False)
        self.preview_mode = tk.StringVar(value="header")
        self.kind_var = tk.StringVar(value=START)
        self.instrument_var = tk.StringVar()
        self.tuning_var = tk.StringVar()
        self.voice_var = tk.StringVar()
        self.solo_var = tk.BooleanVar(value=False)
        self.clef_var = tk.StringVar()
        self.title_var = tk.StringVar()
        self.summary = tk.StringVar(value="Noch keine Analyse. Dateien im ersten Reiter auswählen und analysieren.")

        self._build(parent)

    # --- Aufbau ---------------------------------------------------------------

    def _build(self, parent: tk.Widget) -> None:
        tk.Label(parent, textvariable=self.summary, anchor="w", fg="blue").pack(fill="x", padx=8, pady=(8, 4))

        panes = ttk.PanedWindow(parent, orient="horizontal")
        panes.pack(fill="both", expand=True, padx=8)

        left = tk.Frame(panes)
        toolbar = tk.Frame(left)
        toolbar.pack(fill="x", pady=(0, 4))
        tk.Checkbutton(toolbar, text="Nur zu prüfende Seiten", variable=self.only_review,
                       command=self.refresh_all).pack(side="left")
        tk.Button(toolbar, text="Nächste ⚠", command=lambda: self.select_next_review()).pack(side="right")

        tree_frame = tk.Frame(left)
        tree_frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(tree_frame, columns=("zuordnung", "art", "sicherheit"), selectmode="browse")
        self.tree.heading("#0", text="Seite")
        self.tree.heading("zuordnung", text="Zuordnung")
        self.tree.heading("art", text="Erkannt über")
        self.tree.heading("sicherheit", text="Sicherheit")
        self.tree.column("#0", width=200, stretch=False)
        self.tree.column("zuordnung", width=300)
        self.tree.column("art", width=110, stretch=False)
        self.tree.column("sicherheit", width=80, stretch=False, anchor="e")
        self.tree.tag_configure("review", background="#fff3c4")
        self.tree.tag_configure("ignored", foreground="#999999")
        self.tree.tag_configure("manual", foreground="#1b6e2a")
        self.tree.tag_configure("document", font=("TkDefaultFont", 9, "bold"))
        scrollbar = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="left", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self._on_select)
        panes.add(left, weight=3)

        right = tk.Frame(panes)
        preview_bar = tk.Frame(right)
        preview_bar.pack(fill="x")
        tk.Label(preview_bar, text="Vorschau:").pack(side="left")
        tk.Radiobutton(preview_bar, text="Kopfbereich", value="header", variable=self.preview_mode,
                       command=self.show_preview).pack(side="left")
        tk.Radiobutton(preview_bar, text="Ganze Seite", value="full", variable=self.preview_mode,
                       command=self.show_preview).pack(side="left")
        self.canvas = tk.Canvas(right, background="#e8e8e8", highlightthickness=0, height=260)
        self.canvas.pack(fill="both", expand=True, pady=(4, 6))
        self.canvas.bind("<Configure>", lambda _e: self._schedule_render())
        self._build_editor(right)
        panes.add(right, weight=2)

        self._build_export_row(parent)

    def _build_editor(self, parent: tk.Widget) -> None:
        self.editor = tk.LabelFrame(parent, text="Seite zuordnen", padx=8, pady=6)
        self.editor.pack(fill="x")

        kinds = tk.Frame(self.editor)
        kinds.pack(fill="x")
        for value, text in KIND_LABELS:
            tk.Radiobutton(kinds, text=text, value=value, variable=self.kind_var,
                           command=self._update_field_state).pack(side="left", padx=(0, 6))

        self.fields = tk.Frame(self.editor)
        self.fields.pack(fill="x", pady=(6, 0))
        tk.Label(self.fields, text="Instrument").grid(row=0, column=0, sticky="w")
        self.instrument_box = ttk.Combobox(self.fields, textvariable=self.instrument_var,
                                           values=instrument_names(), width=22)
        self.instrument_box.grid(row=1, column=0, sticky="we", padx=(0, 6))
        tk.Label(self.fields, text="Stimmung").grid(row=0, column=1, sticky="w")
        ttk.Combobox(self.fields, textvariable=self.tuning_var, values=TUNING_CHOICES, width=5,
                     state="readonly").grid(row=1, column=1, padx=(0, 6))
        tk.Label(self.fields, text="Stimme (z. B. 1 oder 1+2)").grid(row=0, column=2, sticky="w")
        tk.Entry(self.fields, textvariable=self.voice_var, width=10).grid(row=1, column=2, sticky="w", padx=(0, 6))
        tk.Label(self.fields, text="Schlüssel").grid(row=0, column=3, sticky="w")
        ttk.Combobox(self.fields, textvariable=self.clef_var, values=CLEF_CHOICES, width=15,
                     state="readonly").grid(row=1, column=3, padx=(0, 6))
        tk.Checkbutton(self.fields, text="Solo", variable=self.solo_var).grid(row=1, column=4)

        buttons = tk.Frame(self.editor)
        buttons.pack(fill="x", pady=(8, 0))
        tk.Button(buttons, text="Übernehmen und nächste ⚠ (Enter)",
                  command=lambda: self.apply(go_next=True)).pack(side="left")
        tk.Button(buttons, text="Übernehmen", command=self.apply).pack(side="left", padx=(6, 0))
        tk.Button(buttons, text="Automatik wiederherstellen", command=self.reset_page).pack(side="right")

        tk.Label(self.editor, text="Erkannter Text:", anchor="w").pack(fill="x", pady=(8, 0))
        self.ocr_text = tk.Text(self.editor, height=3, wrap="word", background="#f6f6f6", relief="flat")
        self.ocr_text.pack(fill="x")

        # Außerhalb des Formulars: auch nutzbar, wenn nur das Dokument (keine Seite) ausgewählt ist.
        title_row = tk.Frame(parent)
        title_row.pack(fill="x", pady=(6, 0))
        tk.Label(title_row, text="Titel des Stücks").pack(side="left")
        tk.Entry(title_row, textvariable=self.title_var).pack(side="left", fill="x", expand=True, padx=6)
        tk.Button(title_row, text="Titel ändern", command=self.apply_title).pack(side="left")

        self.editor.bind_all("<Return>", self._on_return, add="+")
        self._set_editor_enabled(False)

    def _build_export_row(self, parent: tk.Widget) -> None:
        app = self.app
        row = tk.LabelFrame(parent, text="Export", padx=8, pady=6)
        row.pack(fill="x", padx=8, pady=8)
        line1 = tk.Frame(row)
        line1.pack(fill="x")
        tk.Label(line1, text="Export-Ordner").pack(side="left")
        tk.Entry(line1, textvariable=app.output_dir).pack(side="left", fill="x", expand=True, padx=6)
        tk.Button(line1, text="Ordner", command=app.choose_output_dir).pack(side="left")
        line2 = tk.Frame(row)
        line2.pack(fill="x", pady=(6, 0))
        tk.Label(line2, text="Format").pack(side="left")
        tk.OptionMenu(line2, app.export_format, "pdf", "png").pack(side="left", padx=(4, 12))
        tk.Checkbutton(line2, text="Ordner pro Stück", variable=app.group_by_title).pack(side="left")
        tk.Checkbutton(line2, text="Ordner pro Instrument", variable=app.group_by_instrument).pack(side="left", padx=8)
        tk.Checkbutton(line2, text="Kopien derselben Stimme nur einmal", variable=app.skip_copies).pack(side="left")
        self.export_button = tk.Button(line2, text="Exportieren", width=16, command=app.export)
        self.export_button.pack(side="right")

    # --- Daten laden und anzeigen ---------------------------------------------

    def load(self, results: List[DocumentResult]) -> None:
        self.close_documents()
        self.results = results
        self.current = None
        self.refresh_all()
        self.select_next_review(start=None) or self._select_first_page()

    def close_documents(self) -> None:
        for document in self.fitz_docs.values():
            document.close()
        self.fitz_docs.clear()

    def refresh_all(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for d in range(len(self.results)):
            self.tree.insert("", "end", iid=f"d{d}", open=True, tags=("document",))
            self._refresh_document(d)
        self._update_summary()

    def _refresh_document(self, d: int) -> None:
        result = self.results[d]
        analyses, parts = result.assemble()
        self.analyses[d] = analyses
        doc_iid = f"d{d}"
        self.tree.delete(*self.tree.get_children(doc_iid))
        review = sum(a.needs_review for a in analyses)
        self.tree.item(
            doc_iid,
            text=f"{result.title}",
            values=(f"{result.name} – {len(parts)} Stimmen", "", f"⚠ {review}" if review else "✓"),
        )
        prefix = f"{result.title} - "
        for i, analysis in enumerate(analyses):
            if self.only_review.get() and not analysis.needs_review:
                continue
            if analysis.source == "ignoriert":
                name, tags = "— ignoriert —", ("ignored",)
            else:
                name = analysis.output_name[len(prefix):] if analysis.output_name.startswith(prefix) else analysis.output_name
                if analysis.source == "folgeseite":
                    name = f"↳ {name}"
                tags = ("review",) if analysis.needs_review else ("manual",) if analysis.manual else ()
            source = SOURCE_LABELS.get(analysis.source, analysis.source)
            if analysis.copy_number > 1 and analysis.source != "folgeseite":
                source += " · Kopie"
            certainty = "manuell" if analysis.manual else f"{analysis.confidence:.0%}"
            marker = "⚠" if analysis.needs_review else "  "
            self.tree.insert(doc_iid, "end", iid=f"p{d}:{i}", text=f"{marker} Seite {analysis.page_label}",
                             values=(name, source, certainty), tags=tags)

    def _update_summary(self) -> None:
        if not self.results:
            return
        pages = sum(len(r.scans) for r in self.results)
        review = sum(a.needs_review for analyses in self.analyses.values() for a in analyses)
        text = f"{len(self.results)} Dateien, {pages} Seiten"
        text += f" – ⚠ {review} Seiten zu prüfen" if review else " – alles zugeordnet"
        self.summary.set(text)

    def review_count(self) -> int:
        return sum(a.needs_review for analyses in self.analyses.values() for a in analyses)

    # --- Auswahl und Navigation ----------------------------------------------

    def _on_select(self, _event=None) -> None:
        selection = self.tree.selection()
        if not selection or not selection[0].startswith("p"):
            self.current = None
            self._set_editor_enabled(False)
            if selection:
                d = int(selection[0][1:])
                self.title_var.set(self.results[d].title)
            self.show_preview()
            return
        d, i = (int(x) for x in selection[0][1:].split(":"))
        self.current = (d, i)
        self._load_editor(d, i)
        self.show_preview()

    def _select(self, ref: PageRef) -> None:
        iid = f"p{ref[0]}:{ref[1]}"
        if self.tree.exists(iid):
            self.tree.selection_set(iid)
            self.tree.focus(iid)
            self.tree.see(iid)

    def _select_first_page(self) -> None:
        for d in range(len(self.results)):
            children = self.tree.get_children(f"d{d}")
            if children:
                self.tree.selection_set(children[0])
                self.tree.see(children[0])
                return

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
        self.editor.configure(text="Seite zuordnen" if not self.current else
                              f"Seite {self.results[self.current[0]].scans[self.current[1]].page_label} zuordnen – "
                              f"{self.results[self.current[0]].name}")

    def _set_state(self, widget: tk.Widget, state: str) -> None:
        if isinstance(widget, (tk.Frame, tk.LabelFrame)):
            for child in widget.winfo_children():
                self._set_state(child, state)
            return
        try:
            if isinstance(widget, ttk.Combobox):
                readonly = widget is not self.instrument_box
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
        self.title_var.set(result.title)
        self._set_editor_enabled(True)
        self.ocr_text.configure(state="normal")
        self.ocr_text.delete("1.0", tk.END)
        header = result.scans[i].header
        lines = [p.text for p in header.phrases if p.conf >= 40 and p.letters >= 3]
        self.ocr_text.insert("1.0", " · ".join(lines[:12]) or "(kein Text im Kopfbereich erkannt)")
        self.ocr_text.configure(state="disabled")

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
        self._after_change(d, i, go_next)

    def reset_page(self) -> None:
        if not self.current:
            return
        from .core import classify_pages

        d, i = self.current
        result = self.results[d]
        result.decisions[i] = classify_pages(result.scans, result.title)[i]
        self._after_change(d, i, go_next=False)

    def apply_title(self) -> None:
        selection = self.tree.selection()
        if not selection:
            return
        d = int(selection[0][1:].split(":")[0])
        title = self.title_var.get().strip()
        if title:
            self.results[d].title = title
            self._after_change(d, self.current[1] if self.current else 0, go_next=False)

    def _after_change(self, d: int, i: int, go_next: bool) -> None:
        self._refresh_document(d)
        self._update_summary()
        if not (go_next and self.select_next_review((d, i))):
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
        if not self.current or width < 20 or height < 20:
            self.canvas.create_text(width // 2, height // 2, text="Seite auswählen", fill="#777777")
            return
        if self.app.busy:  # PyMuPDF darf nicht gleichzeitig im Export-Thread und hier laufen
            self.canvas.create_text(width // 2, height // 2, text="Bitte warten …", fill="#777777")
            return
        import fitz  # type: ignore

        d, i = self.current
        scan = self.results[d].scans[i]
        page = self._document(d)[scan.page_index]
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
        self.photo = ImageTk.PhotoImage(image)
        self.canvas.create_image(width // 2, height // 2, image=self.photo, anchor="center")
