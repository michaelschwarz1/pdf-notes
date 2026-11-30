from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.font as tkfont
import tkinter.messagebox as messagebox
import tkinter.ttk as ttk
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import design, dnd, instruments, lizenz
from .version import __version__
from .cache import OcrCache
from .core import DocumentResult, analyze_source, register_instrument
from .memory import CorrectionMemory
from .ocr import configure_ocr
from .band_tab import BandPanel
from .export_tab import ExportPanel
from .review import ReviewPanel
from .settings import Settings, cache_dir, config_dir, load_settings, save_settings
from .settings_panel import SettingsPanel
from .sources import IMAGE_EXTENSIONS, Source, find_inputs, group_sources, is_supported

CHECKED, UNCHECKED = "☑", "☐"
APP_TITLE = "Capellio Extract"
STEP_TITLES = ("Noten", "Prüfen", "Export")
DRAWER_NAMES = ("band", "settings")  # Reihenfolge, in der die Panels ihre Drawer anlegen
DRAWER_WIDTH = 600


FILE_TYPES = [
    ("PDF und Bilder", " ".join(f"*{ext}" for ext in [".pdf", *sorted(IMAGE_EXTENSIONS)])),
    ("PDF-Dateien", "*.pdf"),
    ("Bilder", " ".join(f"*{ext}" for ext in sorted(IMAGE_EXTENSIONS))),
]


def find_pdfs(folder: Path, recursive: bool) -> List[Path]:
    pattern = "**/*" if recursive else "*"
    pdfs = [p for p in folder.glob(pattern) if p.is_file() and p.suffix.lower() == ".pdf"]
    return sorted(pdfs, key=lambda p: str(p).lower())


def short_display(source: Source) -> str:
    """Listeneintrag: Datei- bzw. Ordnername vorn, der übergeordnete Ordner nur zur Unterscheidung."""
    first = source.paths[0]
    if source.is_images:
        return f"{first.parent.name} ({len(source.paths)} Bilder)  ·  {first.parent.parent.name}"
    return f"{first.name}  ·  {first.parent.name}"


def default_output_dir() -> Path:
    base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()  # .exe: daneben
    return base / "exports"


class StepBar(tk.Canvas):
    """Schrittanzeige in der Kopfleiste: Kreis mit Nummer bzw. ✓, Text, Badge, Messing-Unterstrich beim aktiven Schritt."""

    HEIGHT = 58
    PAD = 14

    def __init__(self, parent: tk.Misc, on_select: Callable[[int], None],
                 on_badge: Optional[Callable[[int], None]] = None) -> None:
        super().__init__(parent, height=self.HEIGHT, width=480, highlightthickness=0, borderwidth=0,
                         background=design.colors()["head"])
        self.on_select = on_select
        self.on_badge = on_badge
        self._badge_boxes: List[Tuple[int, int, int]] = []
        self._tip_step: Optional[int] = None
        design.Tooltip(self, self._tip_text)
        self.current = 1
        self.done = {1: False, 2: False, 3: False}
        self.locked = {1: False, 2: True, 3: True}
        self.badges: Dict[int, Tuple[str, str]] = {}  # Schritt -> (Text, "warn" | "ok")
        self.tips: Dict[int, str] = {}  # Schritt -> Grund der Sperre (sonst "Erst nach der Analyse")
        self.hover: Optional[int] = None
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", lambda _e: self._set_hover(None))
        self.bind("<Button-1>", self._on_click)
        self._boxes: List[Tuple[int, int, int]] = []
        design.on_theme_change(self.redraw)

    def update_state(self, current: int, done: Dict[int, bool], locked: Dict[int, bool],
                     badges: Dict[int, Tuple[str, str]], tips: Optional[Dict[int, str]] = None) -> None:
        self.current, self.done, self.locked, self.badges = current, done, locked, badges
        self.tips = tips or {}
        self.redraw()

    def _step_at(self, x: int) -> Optional[int]:
        for number, left, right in self._boxes:
            if left <= x < right:
                return number
        return None

    def _badge_at(self, x: int) -> Optional[int]:
        for number, left, right in self._badge_boxes:
            if left <= x < right and self.badges.get(number, ("", ""))[1] == "warn":
                return number
        return None

    def _tip_text(self) -> Optional[str]:
        number = self._tip_step
        if not number or not self.locked.get(number):
            return None
        return self.tips.get(number, "Erst nach der Analyse")

    def _on_motion(self, event) -> None:
        number = self._step_at(event.x)
        self._tip_step = number
        self._set_hover(number if number and not self.locked[number] else None)
        badge = self._badge_at(event.x) if self.on_badge else None
        self.configure(cursor="hand2" if (number and not self.locked[number]) or badge else "")

    def _set_hover(self, number: Optional[int]) -> None:
        if number != self.hover:
            self.hover = number
            self.redraw()

    def _on_click(self, event) -> None:
        number = self._step_at(event.x)
        if number and not self.locked[number]:
            badge = self._badge_at(event.x) if self.on_badge else None
            if badge:
                self.on_badge(badge)
            else:
                self.on_select(number)

    def redraw(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        c = design.colors()
        self.configure(background=c["head"])
        self.delete("all")
        self._boxes = []
        self._badge_boxes = []
        font = tkfont.Font(font=design.FONTS["step"])
        badge_font = tkfont.Font(font=design.FONTS["badge"])
        num_font = design.FONTS["badge"]
        done_color = c["ok"] if design.is_dark() else "#82988A"
        x, mid, radius = 0, self.HEIGHT // 2, 10
        for number, title in enumerate(STEP_TITLES, start=1):
            active = number == self.current
            locked = self.locked[number]
            if number > 1:
                self.create_text(x + 2, mid, text="›", fill=_blend(c["head_muted"], c["head"], 0.4),
                                 font=design.FONTS["step"], anchor="w")
                x += 16
            left = x
            x += self.PAD
            if active:
                ink = c["head_ink"]
            elif locked:
                ink = _blend(c["head_muted"], c["head"], 0.45)
            elif self.hover == number:
                ink = c["head_ink"]
            else:
                ink = c["head_muted"]
            cx = x + radius
            if active:
                self.create_oval(cx - radius, mid - radius, cx + radius, mid + radius, fill=c["brass"],
                                 outline=c["brass"])
                circle_text, circle_ink = str(number), "#192A38"
            elif self.done[number] and not locked:
                self.create_oval(cx - radius, mid - radius, cx + radius, mid + radius, fill=done_color,
                                 outline=done_color)
                circle_text, circle_ink = "✓", "#111E28"
            else:
                self.create_oval(cx - radius, mid - radius, cx + radius, mid + radius, outline=ink)
                circle_text, circle_ink = str(number), ink
            self.create_text(cx, mid, text=circle_text, fill=circle_ink, font=num_font)
            x += 2 * radius + 8
            self.create_text(x, mid, text=title, fill=ink, font=design.FONTS["step"], anchor="w")
            x += font.measure(title)
            badge = self.badges.get(number)
            if badge and not locked:
                text, kind = badge
                color = c["brass"] if kind == "warn" else done_color
                x += 8
                self.create_text(x, mid, text=text, fill=color, font=design.FONTS["badge"], anchor="w")
                self._badge_boxes.append((number, x - 4, x + badge_font.measure(text) + 4))
                x += badge_font.measure(text)
            x += self.PAD
            if active:
                self.create_rectangle(left, self.HEIGHT - 2, x, self.HEIGHT, fill=c["brass"], outline=c["brass"])
            self._boxes.append((number, left, x))
        self.configure(width=x + 4)


def _blend(fg: str, bg: str, alpha: float) -> str:
    return design._blend(fg, bg, alpha)


class PdfNotesApp:
    def __init__(self, root: tk.Tk, settings: Settings | None = None, memory: CorrectionMemory | None = None) -> None:
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1180x800")
        self.root.minsize(1000, 680)
        self.settings = settings if settings is not None else load_settings()
        s = self.settings
        design.init(root, s.theme)
        self._set_window_icon()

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
        self.split_spreads = tk.BooleanVar(value=s.split_spreads)
        self.custom_instruments = tk.StringVar(value=s.custom_instruments)
        self.status_text = tk.StringVar(value="Bereit")
        self.theme_mode = tk.StringVar(value=s.theme if s.theme in ("system", "light", "dark") else "system")
        self.theme_mode.trace_add("write", lambda *_: self._on_theme_mode())
        self._dnd_enabled = False
        self.result_index: Dict[str, int] = {}  # Quelle -> Index in review.results
        self._new_keys: set = set()
        self._error_keys: set = set()
        self._drop_overlay: Optional[design.DropOverlay] = None

        self.memory = memory if memory is not None else CorrectionMemory(config_dir() / "corrections.json")
        self.memory.register_aliases()  # gelernte Schreibweisen gelten sofort
        instruments.set_renames(self.settings.renames)  # eigene Bezeichnungen (Kornett -> Flügelhorn)
        self.events: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self.checked: Dict[str, bool] = {}
        self.sources: Dict[str, Source] = {}
        self.busy = False  # exklusive Arbeit (Export, Seite drehen): Vorschau und fast alles andere gesperrt
        self.analyzing = False  # Analyse läuft: Prüfen ist erlaubt, Export und neue Analyse nicht
        self.current_step = 1
        self.open_panel_name: Optional[str] = None
        self._drawers: Dict[str, tk.Misc] = {}
        self._drawer_calls = 0
        self._ocr = configure_ocr()

        self._build_header()
        self._build_actionbar()
        self.body = ttk.Frame(root, style="TFrame")
        self.body.pack(fill="both", expand=True)
        self.step_frames: Dict[int, ttk.Frame] = {}
        for number in (1, 2, 3):
            self.step_frames[number] = ttk.Frame(self.body, style="TFrame", padding=20)
        self._build_files_step(self.step_frames[1])
        self.review = ReviewPanel(self.step_frames[2], self)
        self.exporter = ExportPanel(self.step_frames[3], self)
        self.band = BandPanel(self.body, self)
        self.settings_panel = SettingsPanel(self.body, self)

        root.bind("<Escape>", self._on_escape)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        if self._ocr.warning:
            self.status_text.set(self._ocr.warning)
        self.update_band_count()
        self.show_step(1)
        self._refresh_go()
        self._refresh_always_box()
        self.dnd_enabled = dnd.attach(
            root, can_drop=lambda: not self.working, on_enter=self.show_drop_overlay, on_leave=self.hide_drop_overlay,
            on_drop=lambda paths: self.add_input_paths(paths, origin="drop"),
            on_refused=lambda: self.status_text.set("Während der Arbeit können keine Noten hinzugefügt werden"))
        self._poll_events()

    def _set_window_icon(self) -> None:
        try:
            self.root.iconbitmap(default=str(design.ASSETS / "brand" / "signet.ico"))
        except tk.TclError:
            try:
                self.root.iconphoto(True, design.image("signet-256"))
            except tk.TclError:  # pragma: no cover
                pass

    # --- Kopfleiste, Statusleiste -------------------------------------------------

    def _build_header(self) -> None:
        header = ttk.Frame(self.root, style="Head.TFrame")
        header.pack(fill="x", side="top")
        self.header = header
        brand = ttk.Frame(header, style="Head.TFrame")
        brand.pack(side="left", padx=(20, 28))
        ttk.Label(brand, image=design.image("logo-dunkel"), style="Head.TLabel").pack(side="left")
        self.product_label = ttk.Label(brand, text="Extract", style="Head.TLabel", font=design.FONTS["product"])
        self.product_label.configure(foreground="#E8E6DF")
        self.product_label.pack(side="left", padx=(10, 0), pady=(3, 0))
        design.on_theme_change(lambda: self.product_label.configure(font=design.FONTS["product"]))

        self.step_bar = StepBar(header, self.show_step, on_badge=lambda _n: self.goto_review("review"))
        self.step_bar.pack(side="left", fill="y")

        areas = ttk.Frame(header, style="Head.TFrame")
        areas.pack(side="right", padx=(0, 12))
        self.area_buttons: Dict[str, ttk.Button] = {}
        self.band_count = 0
        for name, text, command in (("band", "Besetzung", lambda: self.toggle_panel("band")),
                                    ("settings", "Einstellungen", lambda: self.toggle_panel("settings")),
                                    ("about", "Über", self.show_about)):
            button = ttk.Button(areas, text=text, style="Head.Area.TButton", command=command, takefocus=False)
            button.pack(side="left", padx=1)
            self.area_buttons[name] = button

    def _build_actionbar(self) -> None:
        """Aktionsleiste unten (immer dunkel): links Status und Fortschritt, Mitte Zusammenfassung des Schritts,
        rechts „Zurück“ und die Hauptaktion."""
        bar = ttk.Frame(self.root, style="Bar.TFrame", padding=(20, 12))
        bar.pack(fill="x", side="bottom")
        self.action_bar = bar
        bar.columnconfigure(1, weight=1)
        left = ttk.Frame(bar, style="Bar.TFrame")
        left.grid(row=0, column=0, sticky="w")
        ttk.Label(left, textvariable=self.status_text, style="Bar.TLabel", wraplength=300, justify="left").pack(
            side="left")
        self.progress = ttk.Progressbar(left, style="Accent.Bar.Horizontal.TProgressbar", orient="horizontal",
                                        length=120, mode="determinate", maximum=1.0)
        self._progress_visible = False
        self._bar_summaries: Dict[int, ttk.Frame] = {}
        self._bar_actions: Dict[int, ttk.Frame] = {}
        self._bar_back: Dict[int, ttk.Button] = {}
        self._bar_main: Dict[int, ttk.Button] = {}
        for step in (1, 2, 3):
            summary = ttk.Frame(bar, style="Bar.TFrame")
            summary.grid(row=0, column=1, sticky="ew", padx=24)
            actions = ttk.Frame(bar, style="Bar.TFrame")
            actions.grid(row=0, column=2, sticky="e")
            main = ttk.Button(actions, text="", style="Brass.TButton")
            main.pack(side="right")
            back = ttk.Button(actions, text="←  Zurück", style="Bar.TButton",
                              command=lambda n=step: self.show_step(n - 1))
            if step > 1:
                back.pack(side="right", padx=(0, 10))
            self._bar_summaries[step], self._bar_actions[step] = summary, actions
            self._bar_back[step], self._bar_main[step] = back, main
        self._bar_page(1)

    def _bar_page(self, step: int) -> None:
        for number in (1, 2, 3):
            if number == step:
                self._bar_summaries[number].grid()
                self._bar_actions[number].grid()
            else:
                self._bar_summaries[number].grid_remove()
                self._bar_actions[number].grid_remove()

    def bar_summary(self, step: int) -> ttk.Frame:
        """Mittlerer Bereich der Aktionsleiste für ``step``: eigene Labels im Stil ``Bar.*`` hineinpacken."""
        return self._bar_summaries[step]

    def step_button(self, step: int) -> ttk.Button:
        """Der Hauptknopf der Aktionsleiste für ``step`` (z. B. für ``set_busy``)."""
        return self._bar_main[step]

    def set_step_action(self, step: int, text: str, command: Optional[Callable[[], None]] = None,
                        filled: bool = True, enabled: bool = True) -> None:
        """Hauptaktion in Messing: gefüllt = bereit, weiter; nur Kontur = geht, aber es ist noch etwas offen."""
        button = self._bar_main[step]
        button.configure(text=text, style="Brass.TButton" if filled else "BrassOutline.TButton",
                         state="normal" if enabled else "disabled")
        if command is not None:
            button.configure(command=command)

    def set_back(self, step: int, visible: bool) -> None:
        """„← Zurück“ in der Aktionsleiste von ``step`` ein- oder ausblenden (Schritt 1 hat keins)."""
        back = self._bar_back[step]
        if visible and step > 1:
            if not back.winfo_ismapped():
                back.pack(side="right", padx=(0, 10))
        else:
            back.pack_forget()

    def _ocr_info(self) -> str:
        ocr = self._ocr
        if not ocr.binary:
            return "Texterkennung nicht verfügbar"
        return "Texterkennung: Tesseract" + (f" ({ocr.languages})" if ocr.languages else "")

    def set_progress(self, fraction: Optional[float], indeterminate: bool = False) -> None:
        """Fortschrittsbalken in der Statusleiste: ``None`` blendet ihn aus."""
        if fraction is None and not indeterminate:
            self.progress.stop()
            self.progress.pack_forget()
            self._progress_visible = False
            return
        if not self._progress_visible:
            self.progress.pack(side="left", padx=(14, 0), pady=(2, 0))
            self._progress_visible = True
        if indeterminate:
            self.progress.configure(mode="indeterminate")
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.configure(mode="determinate", value=max(0.0, min(1.0, fraction or 0.0)))

    # --- Schritte -------------------------------------------------------------------

    def has_results(self) -> bool:
        return bool(self.review.results)

    @property
    def working(self) -> bool:
        """Hintergrundarbeit läuft (Analyse, Export, Seite drehen): keine neuen Noten, Liste unveränderbar."""
        return self.busy or self.analyzing

    def show_step(self, n: int) -> None:
        """Schritt 1..3 zeigen (2 ab dem ersten fertigen Stück, 3 erst nach der Analyse); schließt offene Panels."""
        if n in (2, 3) and not self.has_results():
            return
        if n == 3 and self.analyzing:
            return
        self.close_panel()
        for number, frame in self.step_frames.items():
            if number == n:
                frame.place(x=0, y=0, relwidth=1, relheight=1)
                frame.lift()
            else:
                frame.place_forget()
        self.current_step = n
        self._bar_page(n)
        if n == 3:
            self.exporter.refresh()  # Prüfbericht nach Korrekturen aktualisieren
        self.update_steps()

    def update_steps(self) -> None:
        """Schrittanzeige neu: ✓ an Schritt 1 nach der Analyse, Badge an Schritt 2, Sperren.

        Während der Analyse ist Schritt 2 ab dem ersten Stück offen (das Badge zählt mit), Schritt 3 gesperrt."""
        has = self.has_results()
        badges: Dict[int, Tuple[str, str]] = {}
        if has:
            count = self.review.review_count()
            if count:
                badges[2] = (f"⚠ {count}", "warn")
            elif not self.analyzing:
                badges[2] = ("✓", "ok")
        tips = {2: "Erst nach dem ersten fertigen Stück"} if self.analyzing else {}
        self.step_bar.update_state(self.current_step, {1: has and not self.analyzing, 2: False, 3: False},
                                   {1: False, 2: not has, 3: not has or self.analyzing}, badges, tips)

    # --- Panels (Drawer) -------------------------------------------------------------

    def make_drawer(self, title: str, name: Optional[str] = None) -> Tuple[ttk.Frame, ttk.Frame, tk.StringVar]:
        """Panel-Gerüst mit Titel, Untertitel, ✕ und Fußzeile („Fertig“ rechts). Gibt (Inhalt, Fußzeile, Untertitel) zurück.

        Ohne ``name`` heißen die Drawer in der Reihenfolge der Aufrufe "band", "settings".
        """
        if name is None:
            name = DRAWER_NAMES[self._drawer_calls] if self._drawer_calls < len(DRAWER_NAMES) else f"panel{self._drawer_calls}"
        self._drawer_calls += 1
        outer = ttk.Frame(self.body, style="LineStrong.TFrame", padding=(1, 0, 0, 0))
        drawer = ttk.Frame(outer, style="Drawer.TFrame")
        drawer.pack(fill="both", expand=True)
        subtitle = tk.StringVar()
        head = ttk.Frame(drawer, style="Drawer.TFrame", padding=(20, 14, 12, 14))
        head.pack(fill="x", side="top")
        ttk.Label(head, text=title, style="DrawerHead.TLabel").pack(side="left")
        ttk.Label(head, textvariable=subtitle, style="DrawerSub.TLabel").pack(side="left", padx=(12, 0), pady=(2, 0))
        ttk.Button(head, text="✕", style="DrawerClose.TButton", command=self.close_panel,
                   takefocus=False).pack(side="right")
        ttk.Frame(drawer, style="Line.TFrame", height=1).pack(fill="x", side="top")
        footer_box = ttk.Frame(drawer, style="Drawer.TFrame")
        footer_box.pack(fill="x", side="bottom")
        ttk.Frame(footer_box, style="Line.TFrame", height=1).pack(fill="x", side="top")
        footer = ttk.Frame(footer_box, style="Drawer.TFrame", padding=(20, 12))
        footer.pack(fill="x")
        ttk.Button(footer, text="Fertig", command=self.close_panel).pack(side="right")
        content = ttk.Frame(drawer, style="Drawer.TFrame", padding=(20, 16))
        content.pack(fill="both", expand=True)
        self._drawers[name] = outer
        return content, footer, subtitle

    def open_panel(self, name: str) -> None:
        """"band" oder "settings": Seitenpanel rechts über dem Inhalt einblenden."""
        outer = self._drawers.get(name)
        if outer is None:
            return
        if self.open_panel_name and self.open_panel_name != name:
            self._drawers[self.open_panel_name].place_forget()
        outer.place(relx=1.0, rely=0.0, anchor="ne", relheight=1.0, width=DRAWER_WIDTH)
        outer.lift()
        self.open_panel_name = name
        self._update_area_buttons()

    def close_panel(self) -> None:
        if self.open_panel_name:
            self._drawers[self.open_panel_name].place_forget()
            self.open_panel_name = None
            self._update_area_buttons()

    def toggle_panel(self, name: str) -> None:
        if self.open_panel_name == name:
            self.close_panel()
        else:
            self.open_panel(name)

    def _on_escape(self, _event=None) -> None:
        if self.open_panel_name:
            self.close_panel()

    def _update_area_buttons(self) -> None:
        for name in ("band", "settings"):
            self.area_buttons[name].configure(
                style="Head.AreaActive.TButton" if self.open_panel_name == name else "Head.Area.TButton")

    def update_band_count(self) -> None:
        """Zahl am Besetzung-Button: Anzahl verschiedener Namen (0 = ohne Zahl)."""
        band = getattr(self, "band", None)
        names = {m.name.strip().lower() for m in band.musicians() if m.name.strip()} if band else set()
        self.band_count = len(names)
        self.area_buttons["band"].configure(text=f"Besetzung · {len(names)}" if names else "Besetzung")

    def _open_url(self, url: str) -> None:
        import webbrowser
        try:
            webbrowser.open(url)
        except Exception:  # pragma: no cover - kein Browser: Adresse steht ja im Dialog
            self.status_text.set(f"Quellcode: {url}")

    def show_license(self, parent: Optional[tk.Misc] = None) -> tk.Toplevel:
        """Fenster mit Lizenzhinweis, Fremdkomponenten und dem vollen AGPL-Text (zum Lesen, kopierbar)."""
        window = tk.Toplevel(parent or self.root)
        window.title("Lizenz – Capellio Extract")
        window.transient(parent or self.root)
        window.geometry("720x620")
        c = design.colors()
        window.configure(background=c["bg"])
        frame = ttk.Frame(window, padding=16)
        frame.pack(fill="both", expand=True)
        buttons = ttk.Frame(frame)
        buttons.pack(fill="x", side="bottom", pady=(12, 0))
        ttk.Button(buttons, text="Schließen", command=window.destroy).pack(side="right")
        text = tk.Text(frame, wrap="word", font=("Consolas", 9), relief="flat", borderwidth=0, padx=12, pady=10,
                       background=c["surface"], foreground=c["ink"])
        scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        parts = [f"{APP_TITLE} {__version__}", lizenz.hinweistext(), "Quellcode: " + lizenz.quelltext(),
                 lizenz.fremdkomponenten_text(), "─" * 60, lizenz.lizenztext()]
        third = lizenz.fremdlizenzen()
        if third:
            parts += ["─" * 60, "Lizenztexte der enthaltenen Fremdkomponenten", third]
        text.insert("1.0", "\n\n".join(parts))
        text.configure(state="disabled")  # lesbar und markierbar, aber nicht änderbar
        window.bind("<Escape>", lambda _e: window.destroy())
        self.license_text = text
        return window

    def show_about(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("Über Capellio Extract")
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.configure(background=design.colors()["bg"])
        box = ttk.Frame(dialog, padding=(32, 28))
        box.pack()
        ttk.Label(box, image=design.image("logo-hell")).pack(anchor="w")
        ttk.Label(box, text=APP_TITLE, font=design.FONTS["heading"]).pack(anchor="w", pady=(14, 0))
        ttk.Label(box, text=f"Version {__version__}  ·  Teil von Capellio", style="Muted.TLabel").pack(
            anchor="w", pady=(2, 10))
        ttk.Label(box, text="Findet Stimmen in gescannten Noten, benennt sie und exportiert sie\n"
                            "als Einzelstimmen, Mappen und Musikerordner.", justify="left").pack(anchor="w")
        ttk.Label(box, text=self._ocr_info(), style="Small.TLabel").pack(anchor="w", pady=(12, 0))
        ttk.Frame(box, style="Line.TFrame", height=1).pack(fill="x", pady=(16, 12))
        ttk.Label(box, text=lizenz.hinweistext(), style="Small.TLabel", justify="left").pack(anchor="w")
        source = ttk.Frame(box)
        source.pack(anchor="w", pady=(6, 0))
        ttk.Label(source, text="Quellcode:", style="Small.TLabel").pack(side="left")
        ttk.Button(source, text=lizenz.quelltext(), style="Link.TButton", cursor="hand2", takefocus=False,
                   command=lambda: self._open_url(lizenz.quelltext())).pack(side="left", padx=(4, 0))
        buttons = ttk.Frame(box)
        buttons.pack(fill="x", pady=(18, 0))
        ttk.Button(buttons, text="Lizenz anzeigen …", command=lambda: self.show_license(dialog)).pack(side="left")
        ttk.Button(buttons, text="Schließen", command=dialog.destroy).pack(side="right")
        dialog.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - dialog.winfo_width()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - dialog.winfo_height()) // 3
        dialog.geometry(f"+{max(0, x)}+{max(0, y)}")
        dialog.bind("<Escape>", lambda _e: dialog.destroy())
        dialog.grab_set()
        dialog.focus_set()

    # --- Thema ---------------------------------------------------------------------------

    def _on_theme_mode(self) -> None:
        mode = self.theme_mode.get()
        if mode in ("system", "light", "dark"):
            design.set_mode(mode)
            self.settings.theme = mode
            self.update_steps()

    # --- Schritt 1: Noten --------------------------------------------------------------

    def _build_files_step(self, frame: ttk.Frame) -> None:
        frame.columnconfigure(0, weight=1)
        frame.columnconfigure(1, weight=0, minsize=300)
        frame.rowconfigure(0, weight=1)

        list_card, inner = design.card(frame, padding=(0, 0))
        list_card.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        toolbar = ttk.Frame(inner, style="Card.TFrame", padding=10)
        toolbar.pack(fill="x")
        ttk.Button(toolbar, text="Dateien hinzufügen …", command=self.add_files).pack(side="left")
        ttk.Button(toolbar, text="Ordner hinzufügen …", command=self.add_folder).pack(side="left", padx=(8, 0))
        ttk.Checkbutton(toolbar, text="mit Unterordnern", variable=self.recursive,
                        style="Card.TCheckbutton").pack(side="left", padx=(14, 0))
        for text, command in (("Liste leeren", self.clear_files), ("Keine", lambda: self.set_all(False)),
                              ("Alle", lambda: self.set_all(True))):
            ttk.Button(toolbar, text=text, style="Card.Link.TButton", command=command,
                       takefocus=False).pack(side="right", padx=(8, 0))
        ttk.Frame(inner, style="Line.TFrame", height=1).pack(fill="x")

        self.list_area = ttk.Frame(inner, style="Card.TFrame")
        self.list_area.pack(fill="both", expand=True)
        self.files = ttk.Treeview(self.list_area, columns=("check", "name", "status"), show="headings", height=12)
        self.files.heading("check", text="")
        self.files.heading("name", text="Stück (Datei oder Bilderordner)", anchor="w")
        self.files.heading("status", text="Status", anchor="w")
        self.files.column("check", width=40, stretch=False, anchor="center")
        self.files.column("name", width=420)
        self.files.column("status", width=400)
        self.files_scroll = ttk.Scrollbar(self.list_area, orient="vertical", command=self.files.yview)
        self.files.configure(yscrollcommand=self._files_scrolled)
        self.files.bind("<Button-1>", self._on_click)
        self.files.bind("<Motion>", self._on_files_motion)
        self.files.bind("<space>", self._on_space)
        self._style_file_tags()
        design.on_theme_change(self._style_file_tags)
        self.empty = design.EmptyState(
            inner, icon="file", dashed=True, surface="surface", title="Noch keine Noten ausgewählt",
            text=self._empty_text())
        # Ablagestreifen unter der Liste: nur sichtbar, wenn Drag & Drop aktiv ist (app.dnd_enabled)
        self.drop_strip = ttk.Frame(inner, style="Soft.TFrame", padding=(14, 9))
        ttk.Label(self.drop_strip, text="Dateien oder ganze Ordner hierher ziehen", style="Soft.Muted.TLabel").pack()
        self._inner_files = inner
        self._show_list_or_empty()

        side = ttk.Frame(frame, style="TFrame")
        side.grid(row=0, column=1, sticky="new")
        run_card, run = design.card(side, "Für diesen Durchlauf")
        run_card.pack(fill="x")
        ttk.Checkbutton(run, text="Ganze Seiten lesen", variable=self.full_pages,
                        style="Card.TCheckbutton").pack(anchor="w")
        ttk.Label(run, text="Findet auch zwei Stimmen untereinander auf einer Seite. Dauert etwa doppelt so lange.",
                  style="Card.Small.TLabel", wraplength=240, justify="left").pack(anchor="w", padx=(22, 0))
        ttk.Checkbutton(run, text="Doppelseiten teilen", variable=self.split_spreads,
                        style="Card.TCheckbutton").pack(anchor="w", pady=(10, 0))
        ttk.Label(run, text="Zwei Seiten nebeneinander auf einem Querformat-Blatt (z. B. A3-Scans) werden zu "
                            "einzelnen Seiten. Leere Hälften entfallen.",
                  style="Card.Small.TLabel", wraplength=240, justify="left").pack(anchor="w", padx=(22, 0))

        ref = ttk.Frame(side, style="Soft.TFrame", padding=(14, 12))
        ref.pack(fill="x", pady=(16, 0))
        row = ttk.Frame(ref, style="Soft.TFrame")
        row.pack(fill="x")
        ttk.Label(row, text="Gilt immer, siehe", style="Soft.Muted.TLabel").pack(side="left")
        ttk.Button(row, text="Einstellungen", style="Soft.Link.TButton", takefocus=False,
                   command=lambda: self.open_panel("settings")).pack(side="left", padx=(2, 0))
        ttk.Label(row, text=":", style="Soft.Muted.TLabel").pack(side="left")
        self.always_label = ttk.Label(ref, style="Soft.Muted.TLabel", justify="left", wraplength=250)
        self.always_label.pack(anchor="w", pady=(6, 0))
        for var in (self.ocr_if_empty, self.correct_photos, self.use_cache, self.custom_instruments):
            var.trace_add("write", lambda *_: self._refresh_always_box())

        # Hauptaktion und Hinweis wohnen in der Aktionsleiste
        self.analyze_button = self.step_button(1)
        ttk.Label(self.bar_summary(1), text="Danach geht es automatisch weiter zu „Prüfen“.",
                  style="Bar.Muted.TLabel").pack(side="left")
        self.set_step_action(1, "Stücke analysieren", self.analyze, filled=True, enabled=False)

    def _files_scrolled(self, first: str, last: str) -> None:
        """Scrollbalken nur zeigen, wenn die Liste länger ist als der sichtbare Bereich."""
        self.files_scroll.set(first, last)
        if float(first) <= 0.0 and float(last) >= 1.0:
            self.files_scroll.pack_forget()
        elif not self.files_scroll.winfo_ismapped():
            self.files.pack_forget()
            self.files_scroll.pack(side="right", fill="y")
            self.files.pack(side="left", fill="both", expand=True)

    def _style_file_tags(self) -> None:
        c = design.colors()
        self.files.tag_configure("err", foreground=c["err"])
        self.files.tag_configure("new", background=c["accent_tint"])

    def _empty_text(self) -> str:
        base = "PDFs, Scans oder Handyfotos oben hinzufügen. Bilder im selben Ordner werden zu einem Stück zusammengefasst."
        if self.dnd_enabled:
            return "Dateien oder ganze Ordner hierher ziehen oder oben hinzufügen. " \
                   "Bilder im selben Ordner werden zu einem Stück zusammengefasst."
        return base

    @property
    def dnd_enabled(self) -> bool:
        """Ob Drag & Drop angeschlossen ist (steuert Ablagestreifen und Drop-Texte)."""
        return self._dnd_enabled

    @dnd_enabled.setter
    def dnd_enabled(self, value: bool) -> None:
        self._dnd_enabled = bool(value)
        if hasattr(self, "empty"):
            self.empty.text = self._empty_text()
            self.empty.redraw()
            self._show_list_or_empty()

    def show_drop_overlay(self) -> None:
        """Ablage-Überlagerung über dem Inhaltsbereich zeigen (für den Drag-&-Drop-Anschluss)."""
        if self._drop_overlay is None:
            self._drop_overlay = design.DropOverlay(self.body)
        self._drop_overlay.show()

    def hide_drop_overlay(self) -> None:
        if self._drop_overlay is not None:
            self._drop_overlay.hide()

    def _show_list_or_empty(self) -> None:
        self.drop_strip.pack_forget()
        if self.files.get_children():
            self.empty.pack_forget()
            if self.dnd_enabled:
                self.drop_strip.pack(side="bottom", fill="x", padx=14, pady=(0, 14))
            self.files.pack(side="left", fill="both", expand=True)
            self.list_area.pack(fill="both", expand=True)
        else:
            self.list_area.pack_forget()
            self.files.pack_forget()
            self.files_scroll.pack_forget()
            self.empty.pack(fill="both", expand=True, padx=14, pady=14)

    def _refresh_always_box(self) -> None:
        items = []
        if self.ocr_if_empty.get():
            items.append("Texterkennung bei Scans")
        if self.correct_photos.get():
            items.append("Fotos entzerren")
        if self.use_cache.get():
            items.append("Zwischenspeicher")
        custom = [n for n in self.custom_instruments.get().split(",") if n.strip()]
        if custom:
            items.append(f"{len(custom)} eigene{'s Instrument' if len(custom) == 1 else ' Instrumente'}")
        self.always_label.configure(text="\n".join("•  " + i for i in items) if items else "Nichts aktiv.")

    def _refresh_go(self) -> None:
        count = sum(1 for key in self.files.get_children() if self.checked.get(key))
        text = "Stücke analysieren" if count == 0 else f"{count} {'Stück' if count == 1 else 'Stücke'} analysieren"
        self.set_step_action(1, text, self.analyze, filled=True, enabled=not (count == 0 or self.working))

    def add_input_paths(self, paths: List[Path], origin: str = "dialog") -> int:
        """Einziger Weg, Noten hinzuzufügen (Datei-Dialog, Ordner-Dialog, Drag & Drop).

        Ordner werden aufgelöst (mit/ohne Unterordner laut Einstellung), Dateien gruppiert (Bilder je Ordner
        ein Stück). Wechselt zu Schritt 1, markiert neue Zeilen kurz und meldet das Ergebnis im Status.
        Gibt die Zahl der neu hinzugefügten Stücke zurück.
        """
        if self.working:
            return 0
        sources: List[Source] = []
        files: List[Path] = []
        skipped = 0
        for raw in paths:
            path = Path(raw)
            if path.is_dir():
                sources.extend(find_inputs(path, self.recursive.get()))
            elif is_supported(path):
                files.append(path)
            else:
                skipped += 1
        sources.extend(group_sources(files))
        added = self._add_sources(sources, mark_new=True)
        if self.current_step != 1:
            self.show_step(1)
        if added:
            message = f"{added} {'Stück' if added == 1 else 'Stücke'} hinzugefügt"
        elif sources:
            message = "Schon in der Liste"
        elif skipped:
            message = ""
        else:
            message = "Keine Noten gefunden"
        if skipped:
            note = f"{skipped} {'Datei' if skipped == 1 else 'Dateien'} übersprungen (kein PDF/Bild)"
            message = f"{message}, {note}" if message else note
        self.status_text.set(message)
        return added

    def _add_paths(self, paths: List[Path]) -> int:
        return self.add_input_paths(paths, origin="code")

    def _add_sources(self, sources: List[Source], mark_new: bool = False) -> int:
        added = 0
        fresh: List[str] = []
        for source in sources:
            key = source.key
            if key in self.checked:
                continue
            self.checked[key] = True
            self.sources[key] = source
            self.files.insert("", "end", iid=key, values=(CHECKED, short_display(source), ""),
                              tags=("new",) if mark_new else ())
            if mark_new:
                fresh.append(key)
                self._new_keys.add(key)
            added += 1
        self._show_list_or_empty()
        self._refresh_go()
        if fresh:
            self.files.see(fresh[-1])
            self.root.after(2500, lambda keys=fresh: self._clear_new(keys))
        return added

    def _clear_new(self, keys: List[str]) -> None:
        for key in keys:
            self._new_keys.discard(key)
            if self.files.exists(key):
                self._apply_tags(key)

    def _apply_tags(self, key: str, error: Optional[bool] = None) -> None:
        if error is not None:
            if error:
                self._error_keys.add(key)
            else:
                self._error_keys.discard(key)
        tags = (("err",) if key in self._error_keys else ()) + (("new",) if key in self._new_keys else ())
        self.files.item(key, tags=tags)

    def add_files(self) -> None:
        selected = filedialog.askopenfilenames(filetypes=FILE_TYPES, initialdir=self.settings.last_input_dir or None)
        if selected:
            self.settings.last_input_dir = str(Path(selected[0]).parent)
            self.add_input_paths([Path(p) for p in selected], origin="dialog")

    def add_folder(self) -> None:
        selected = filedialog.askdirectory(initialdir=self.settings.last_input_dir or None)
        if not selected:
            return
        self.settings.last_input_dir = selected
        self.add_input_paths([Path(selected)], origin="dialog")

    def clear_files(self) -> None:
        if self.working:
            return
        self.files.delete(*self.files.get_children())
        self.checked.clear()
        self.sources.clear()
        self.result_index.clear()
        self._new_keys.clear()
        self._error_keys.clear()
        self._show_list_or_empty()
        self._refresh_go()

    def set_all(self, value: bool) -> None:
        for key in self.checked:
            self._set_checked(key, value)

    def _set_checked(self, key: str, value: bool) -> None:
        if self.working:
            return
        self.checked[key] = value
        self.files.set(key, "check", CHECKED if value else UNCHECKED)
        self._refresh_go()

    def _on_click(self, event) -> None:
        if self.files.identify_region(event.x, event.y) != "cell":
            return
        key = self.files.identify_row(event.y)
        if not key:
            return
        if self.files.identify_column(event.x) == "#3" and key in self.result_index and not self.busy:
            status = self.files.set(key, "status")
            self.goto_review("review" if status.startswith("⚠") else "all", self.result_index[key])
            return
        self._set_checked(key, not self.checked[key])

    def _on_files_motion(self, event) -> None:
        key = self.files.identify_row(event.y)
        link = (bool(key) and key in self.result_index and self.files.identify_column(event.x) == "#3"
                and self.files.identify_region(event.x, event.y) == "cell")
        self.files.configure(cursor="hand2" if link else "")

    def goto_review(self, filter: str = "review", document: Optional[int] = None) -> None:
        """Schritt 2 zeigen, Filter setzen und zum Stück ``document`` bzw. zur ersten offenen Seite springen."""
        if not self.has_results():
            return
        review = self.review
        self.show_step(2)
        if hasattr(review, "set_filter"):
            review.set_filter(filter)
        else:  # ältere ReviewPanel-Fassung ohne Filter-Chips
            review.only_review.set(filter == "review")
            review.refresh_all()
        if document is not None:
            if hasattr(review, "show_document"):
                review.show_document(document)
            else:
                review.select_document(document)
        elif filter == "review":
            review.select_next_review(start=None)

    def _on_space(self, _event) -> None:
        for key in self.files.selection():
            self._set_checked(key, not self.checked[key])

    def _set_file_status(self, key: str, symbol: str, text: str, error: bool = False) -> None:
        if not self.files.exists(key):
            return
        self.files.set(key, "status", f"{symbol} {text}")
        self._apply_tags(key, error)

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
        """Exklusive Arbeit (Export, Seite drehen) an- oder ausschalten; die Analyse hat ein eigenes Flag."""
        self.busy = busy
        self._apply_work_state()
        if not busy:
            self.review.show_preview()

    def set_analyzing(self, analyzing: bool) -> None:
        """Analyse läuft: Prüfen bleibt möglich, Export und neue Analyse sind gesperrt."""
        self.analyzing = analyzing
        self._apply_work_state()
        self.review._update_summary()
        self.review._update_rotate_buttons()
        self.update_steps()

    def _apply_work_state(self) -> None:
        export_button = getattr(self.exporter, "export_button", None)
        if export_button is not None:
            export_button.config(state="disabled" if self.working else "normal")
        for step in (2, 3):  # „Zurück“ sperrt nur bei exklusiver Arbeit; in der Analyse darf man zu Schritt 1
            self._bar_back[step].configure(state="disabled" if self.busy else "normal")
        self._refresh_go()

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
        split_spreads = self.split_spreads.get()
        self.save_settings()
        self.review.reset()  # alte Ergebnisse weg; neue Stücke kommen einzeln über _piece_done
        self.result_index = {}
        self.set_analyzing(True)
        self.set_progress(0.0)
        for key in selected:
            self._set_file_status(key, "…", "wartet")
        total_pieces = len(selected)

        def status(key: str, symbol: str, text: str, error: bool = False) -> None:
            self.post(lambda: self._set_file_status(key, symbol, text, error))

        def progress(number: int, key: str, done: int, total: int, step: str) -> None:
            fraction = (number - 1 + (done / total if total else 0)) / total_pieces
            self.post(lambda: self._set_file_status(key, "…", f"{step} {done}/{total}"))
            self.post(lambda: self.set_progress(fraction))

        def fresh_memory(previous: CorrectionMemory) -> CorrectionMemory:
            """Aktueller Stand des Korrektur-Gedächtnisses: Der Snapshot entsteht im Tk-Thread (dort wird
            geschrieben), der Analyse-Thread wartet kurz darauf. So wirken Korrekturen an schon fertigen
            Stücken auf die folgenden."""
            box: "queue.Queue[CorrectionMemory]" = queue.Queue(maxsize=1)
            self.post(lambda: box.put(self.memory.snapshot()))
            try:
                return box.get(timeout=10)
            except queue.Empty:  # pragma: no cover - Oberfläche hängt oder ist schon geschlossen
                return previous

        def work() -> None:
            nonlocal memory
            try:
                for number, key in enumerate(selected, start=1):
                    source = self.sources[key]
                    self.post(lambda n=number, s=source: self.status_text.set(f"Stück {n}/{total_pieces}: {s.name}"))
                    try:
                        if number > 1:
                            memory = fresh_memory(memory)
                        result = analyze_source(source, use_ocr=use_ocr, cache=cache, full_pages=full_pages,
                                                split_spreads=split_spreads,
                                                progress=lambda done, total, step, k=key, n=number:
                                                progress(n, k, done, total, step))
                        restored = memory.apply(result)
                        analyses, parts = result.assemble()
                    except Exception as exc:  # pragma: no cover - UI path
                        status(key, "✕", f"Fehler: {exc}", error=True)
                        continue
                    review = sum(a.needs_review for a in analyses)
                    text = (f"{result.title}: {len(parts)} Stimmen"
                            + (f", {review} prüfen" if review else "")
                            + (f", {restored} Korrekturen übernommen" if restored else ""))
                    status(key, "⚠" if review else "✓", text)
                    # Ab hier gehört das Ergebnis dem Tk-Thread; der Analyse-Thread fasst es nicht mehr an.
                    self.post(lambda k=key, r=result: self._piece_done(k, r))
                    self.post(lambda n=number: self.set_progress(n / total_pieces))
            finally:
                self.post(self._analysis_done)

        threading.Thread(target=work, daemon=True).start()

    def _piece_done(self, key: str, result: DocumentResult) -> None:
        """Tk-Thread: ein Stück ist fertig analysiert und erscheint sofort in „Prüfen“."""
        self.result_index[key] = self.review.add_result(result)
        self.update_steps()  # Schritt 2 ist ab dem ersten Stück offen, das Badge zählt mit

    def _analysis_done(self) -> None:
        self.set_analyzing(False)
        self.set_progress(None)
        count = len(self.review.results)
        if not count:
            self.status_text.set("Keine Datei konnte analysiert werden.")
            return
        self.status_text.set(f"Analyse fertig: {count} {'Stück' if count == 1 else 'Stücke'}")
        self.exporter.load()  # Export und Besetzungsprüfung erst jetzt, wenn alle Stücke da sind
        self.review.show_preview()
        self.review.refresh_empty_hint()  # „werden noch analysiert …“ durch den endgültigen Hinweis ersetzen
        if self.current_step == 1:  # wer schon prüft, bleibt dort
            self.show_step(2)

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
        s.split_spreads = self.split_spreads.get()
        s.custom_instruments = self.custom_instruments.get()
        s.theme = self.theme_mode.get()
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
    design.register_private_fonts()
    root = dnd.create_root()  # mit Drag & Drop, falls tkinterdnd2 verfügbar ist
    PdfNotesApp(root)
    root.mainloop()
