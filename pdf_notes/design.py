"""Capellio-Design für die Tk-Oberfläche: Farben (hell/dunkel), Schriften, ttk-Styles, Bausteine.

Ablauf: ``register_private_fonts()`` (vor ``tk.Tk()``), danach ``init(root, mode)``.
``set_mode`` wechselt das Thema live; klassische tk-Widgets werden mit ``register`` gefärbt,
Treeview-Tags, Canvas-Zeichnungen u. Ä. über ``on_theme_change``.
"""

from __future__ import annotations

import sys
import tkinter as tk
import tkinter.font as tkfont
import tkinter.ttk as ttk
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageTk

ASSETS = Path(__file__).parent / "assets"


def _blend(fg: str, bg: str, alpha: float) -> str:
    """``fg`` mit Deckkraft ``alpha`` über ``bg`` (beides #RRGGBB)."""
    a = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * alpha + y * (1 - alpha)):02X}" for x, y in zip(a, b))


# --- Tokens (Capellio, aus dem Mockup) ------------------------------------------------

LIGHT: Dict[str, str] = {
    "bg": "#F6F3EC", "surface": "#FFFDF8", "surface2": "#F0EDE5", "line": "#DCD8CD", "line_strong": "#C9C4B6",
    "ink": "#192A38", "muted": "#56636D", "faint": "#63717C",
    "primary": "#192A38", "on_primary": "#F6F3EC",
    "accent": "#7D5F2C", "accent_tint": "#F3E8D3",
    "ok": "#56695C", "ok_tint": "#E4EAE5", "warn": "#7D5F2C", "err": "#A23B36",
    "sel": "#E1E6E9", "head": "#192A38", "head_ink": "#F6F3EC", "head_muted": "#A9B3BA", "brass": "#D0AA72",
    "preview_bg": "#E8E6DF",
}
DARK: Dict[str, str] = {
    "bg": "#192A38", "surface": "#1F3243", "surface2": "#243A4C", "line": "#2F4557", "line_strong": "#3A5266",
    "ink": "#F6F3EC", "muted": "#B5BEC5", "faint": "#8E9BA5",
    "primary": "#D0AA72", "on_primary": "#192A38",
    "accent": "#D0AA72", "accent_tint": _blend("#D0AA72", "#1F3243", 0.14),
    "ok": "#82988A", "ok_tint": _blend("#82988A", "#192A38", 0.16), "warn": "#D0AA72", "err": "#E08A84",
    "sel": "#2B4255", "head": "#111E28", "head_ink": "#F6F3EC", "head_muted": "#8E9BA5", "brass": "#D0AA72",
    "preview_bg": "#142330",
}

# --- Zustand ----------------------------------------------------------------------------

_root: Optional[tk.Misc] = None
_colors: Dict[str, str] = dict(LIGHT)
_dark = False
_mode_request = "system"
_callbacks: List[Callable[[], None]] = []
_registered: List[Tuple[tk.Misc, Dict[str, str]]] = []
_images: Dict[str, ImageTk.PhotoImage] = {}
_fonts_registered = False

FONTS: Dict[str, tuple] = {
    "body": ("Segoe UI", 10), "small": ("Segoe UI", 9), "medium": ("Segoe UI", 10),
    "semibold": ("Segoe UI", 10, "bold"), "title": ("Segoe UI", 10, "bold"), "step": ("Segoe UI", 10),
    "mono": ("Consolas", 9), "kpi": ("Segoe UI", 15, "bold"), "heading": ("Segoe UI", 12, "bold"),
    "link": ("Segoe UI", 10, "underline"), "badge": ("Segoe UI", 9, "bold"), "product": ("Segoe UI", 14),
    "display": ("Georgia", 18),
}


def colors() -> Dict[str, str]:
    return _colors


def is_dark() -> bool:
    return _dark


def on_theme_change(callback: Callable[[], None]) -> None:
    _callbacks.append(callback)


def register(widget: tk.Misc, **options_to_tokens: str) -> None:
    """Färbt ein klassisches tk-Widget sofort und bei jedem Themenwechsel: register(w, background="surface")."""
    _registered.append((widget, options_to_tokens))
    _apply_registered_one(widget, options_to_tokens)


def _apply_registered_one(widget: tk.Misc, options: Dict[str, str]) -> None:
    try:
        widget.configure(**{key: _colors.get(token, token) for key, token in options.items()})
    except tk.TclError:
        pass


def resolve_mode(mode: str) -> str:
    """"system" -> "light"/"dark" (Windows-Einstellung „Apps“), sonst unverändert."""
    if mode in ("light", "dark"):
        return mode
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
                return "light" if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] else "dark"
        except OSError:
            pass
    return "light"


# --- Schriften ----------------------------------------------------------------------------

def register_private_fonts() -> None:
    """Inter-TTFs nur für diesen Prozess laden (Windows, AddFontResourceExW mit FR_PRIVATE); sonst nichts."""
    global _fonts_registered
    if _fonts_registered or sys.platform != "win32":
        return
    _fonts_registered = True
    try:
        import ctypes

        add = ctypes.windll.gdi32.AddFontResourceExW
        for ttf in sorted((ASSETS / "fonts").glob("*.ttf")):
            add(str(ttf), 0x10, 0)  # FR_PRIVATE
    except Exception:  # pragma: no cover - ohne Schrift fällt die Oberfläche auf Segoe UI zurück
        pass


def _pick_fonts(root: tk.Misc) -> None:
    families = {name.lower(): name for name in tkfont.families(root)}

    def has(name: str) -> bool:
        return name.lower() in families

    inter = has("Inter")
    base = "Inter" if inter else "Segoe UI"
    medium = ("Inter Medium", "") if has("Inter Medium") else (base, "")
    if has("Inter SemiBold"):
        semibold = ("Inter SemiBold", "")
    elif inter:
        semibold = ("Inter", "bold")
    elif has("Segoe UI Semibold"):
        semibold = ("Segoe UI Semibold", "")
    else:
        semibold = (base, "bold")
    mono = "Consolas" if has("Consolas") else "Courier New"

    def font(family: Tuple[str, str], size: int, *extra: str) -> tuple:
        style = " ".join(s for s in (family[1], *extra) if s)
        return (family[0], size, style) if style else (family[0], size)

    FONTS.update({
        "body": font((base, ""), 10), "small": font((base, ""), 9), "medium": font(medium, 10),
        "semibold": font(semibold, 10), "title": font(semibold, 10), "step": font(medium, 10),
        "mono": (mono, 9), "kpi": font(semibold, 15), "heading": font(semibold, 12),
        "link": font((base, ""), 10, "underline"), "badge": font(semibold, 9), "product": font(medium, 14),
        "display": ("DM Serif Display", 18) if has("DM Serif Display") else ("Georgia", 18),
    })
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkCaptionFont", "TkHeadingFont", "TkTooltipFont"):
        try:
            tkfont.nametofont(name, root).configure(family=base, size=10)
        except tk.TclError:
            pass
    try:
        tkfont.nametofont("TkFixedFont", root).configure(family=mono, size=9)
    except tk.TclError:
        pass


# --- Styles -------------------------------------------------------------------------------

_INDICATOR_SIZE = 16
_INDICATOR_GAP = 7
_indicators: Dict[str, ImageTk.PhotoImage] = {}


def _draw_indicator(kind: str, state: str) -> Image.Image:
    """Kontrollkästchen bzw. Optionsfeld, vierfach groß gezeichnet und geglättet verkleinert."""
    from PIL import ImageDraw

    c, scale = _colors, 4
    size = _INDICATOR_SIZE * scale
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    box = (1 * scale, 1 * scale, size - 1 * scale - 1, size - 1 * scale - 1)
    on, disabled = state.startswith("on"), state.endswith("disabled")
    border = c["line_strong"] if disabled else (c["primary"] if on else c["faint"])
    fill = c["surface2"] if disabled else c["surface"]
    width = round(1.5 * scale)
    if kind == "check":
        if on and not disabled:
            fill = c["primary"]
        draw.rounded_rectangle(box, radius=2 * scale, fill=fill, outline=border, width=width)
        if on:
            mark = c["faint"] if disabled else c["on_primary"]
            points = [(4.2 * scale, 8.3 * scale), (6.8 * scale, 10.9 * scale), (11.8 * scale, 5.3 * scale)]
            draw.line(points, fill=mark, width=round(1.9 * scale), joint="curve")
    else:
        draw.ellipse(box, fill=fill, outline=border, width=width)
        if on:
            dot = c["faint"] if disabled else c["primary"]
            r = 3.6 * scale
            draw.ellipse((size / 2 - r, size / 2 - r, size / 2 + r, size / 2 + r), fill=dot)
    small = image.resize((_INDICATOR_SIZE, _INDICATOR_SIZE), Image.LANCZOS)
    padded = Image.new("RGBA", (_INDICATOR_SIZE + _INDICATOR_GAP, _INDICATOR_SIZE), (0, 0, 0, 0))
    padded.paste(small, (0, 0))  # Abstand zum Text als transparenter Rand (Bild-Elemente kennen kein Padding)
    return padded


def _indicator_elements(style: ttk.Style) -> None:
    """Eigene Indikatoren statt der clam-Zeichnung (deren Haken wirkt wie ein Kreuz).

    Die Elemente entstehen einmal; bei Themawechsel werden nur die Bilder neu gemalt.
    """
    states = ("off", "on", "off_disabled", "on_disabled")
    created = bool(_indicators)
    for kind in ("check", "radio"):
        for state in states:
            key = f"{kind}_{state}"
            image = _draw_indicator(kind, state)
            if key in _indicators:
                _indicators[key].paste(image)
            else:
                _indicators[key] = ImageTk.PhotoImage(image)
    if created:
        return
    for kind, element, ttk_name in (("check", "Capellio.Check.indicator", "TCheckbutton"),
                                    ("radio", "Capellio.Radio.indicator", "TRadiobutton")):
        img = _indicators
        style.element_create(element, "image", img[f"{kind}_off"],
                             ("selected", "disabled", img[f"{kind}_on_disabled"]),
                             ("disabled", img[f"{kind}_off_disabled"]),
                             ("selected", img[f"{kind}_on"]),
                             border=0, sticky="w")
        label = "Checkbutton" if kind == "check" else "Radiobutton"
        style.layout(ttk_name, [(f"{label}.padding", {"sticky": "nswe", "children": [
            (element, {"side": "left", "sticky": ""}),
            (f"{label}.focus", {"side": "left", "sticky": "w", "children": [
                (f"{label}.label", {"sticky": "nswe"})]})]})])

def _apply_styles(root: tk.Misc) -> None:
    c = _colors
    style = ttk.Style(root)
    style.theme_use("clam")
    f = FONTS
    root.configure(background=c["bg"])

    style.configure(".", background=c["bg"], foreground=c["ink"], font=f["body"], bordercolor=c["line"],
                    lightcolor=c["line"], darkcolor=c["line"], troughcolor=c["line"], focuscolor=c["accent"],
                    selectbackground=c["sel"], selectforeground=c["ink"], insertcolor=c["ink"])

    # Flächen-Varianten: Grund, Text, gedämpfter Text, Ok, Warnung, Fehler, Link
    variants = {
        "": (c["bg"], c["ink"], c["muted"], c["ok"], c["warn"], c["err"], c["accent"]),
        "Card.": (c["surface"], c["ink"], c["muted"], c["ok"], c["warn"], c["err"], c["accent"]),
        "Soft.": (c["surface2"], c["ink"], c["muted"], c["ok"], c["warn"], c["err"], c["accent"]),
        "Head.": (c["head"], c["head_ink"], c["head_muted"], c["ok"] if _dark else "#82988A", c["brass"],
                  "#E08A84", c["brass"]),
    }
    _indicator_elements(style)
    for p, (bg, ink, muted, ok, warn, err, link) in variants.items():
        style.configure(f"{p}TFrame", background=bg)
        style.configure(f"{p}TLabel", background=bg, foreground=ink, font=f["body"])
        style.configure(f"{p}Muted.TLabel", background=bg, foreground=muted)
        style.configure(f"{p}Small.TLabel", background=bg, foreground=muted, font=f["small"])
        style.configure(f"{p}Title.TLabel", background=bg, foreground=ink, font=f["semibold"])
        style.configure(f"{p}Ok.TLabel", background=bg, foreground=ok)
        style.configure(f"{p}Warn.TLabel", background=bg, foreground=warn)
        style.configure(f"{p}Err.TLabel", background=bg, foreground=err)
        for kind, indicator in (("TCheckbutton", True), ("TRadiobutton", True)):
            style.configure(f"{p}{kind}", background=bg, foreground=ink, font=f["body"], focuscolor=bg,
                            indicatorbackground=c["surface"], indicatorforeground=c["on_primary"],
                            indicatormargin=(0, 1, 6, 1), upperbordercolor=c["faint"], lowerbordercolor=c["faint"],
                            bordercolor=c["faint"], lightcolor=c["surface"], darkcolor=c["surface"])
            style.map(f"{p}{kind}", background=[("active", bg)], foreground=[("disabled", c["faint"])],
                      indicatorbackground=[("selected", c["primary"] if kind == "TCheckbutton" else c["surface"]),
                                           ("disabled", c["surface2"]), ("!selected", c["surface"])],
                      indicatorforeground=[("selected", c["on_primary"] if kind == "TCheckbutton" else c["primary"]),
                                           ("disabled", c["faint"])],
                      upperbordercolor=[("selected", c["primary"]), ("active", c["ink"])],
                      lowerbordercolor=[("selected", c["primary"]), ("active", c["ink"])])
        for name, color in (("Link.TButton", link), ("Danger.Link.TButton", err)):
            style.configure(f"{p}{name}", background=bg, foreground=color, font=f["link"], relief="flat",
                            borderwidth=0, padding=(0, 2), focuscolor=bg, bordercolor=bg, lightcolor=bg, darkcolor=bg)
            style.map(f"{p}{name}", background=[("active", bg), ("pressed", bg)],
                      foreground=[("disabled", c["faint"]), ("active", color)])

    # Sekundär-Button
    style.configure("TButton", background=c["surface"], foreground=c["ink"], font=f["medium"], padding=(14, 6),
                    relief="raised", borderwidth=1, bordercolor=c["line_strong"], lightcolor=c["surface"],
                    darkcolor=c["surface"], focuscolor=c["surface"], anchor="center")
    style.map("TButton", background=[("disabled", c["surface2"]), ("pressed", c["surface2"]), ("active", c["surface"])],
              foreground=[("disabled", c["faint"])], bordercolor=[("active", c["faint"]), ("disabled", c["line"])],
              lightcolor=[("pressed", c["surface2"])], darkcolor=[("pressed", c["surface2"])])
    # Kleiner Symbol-Knopf (z. B. Seite drehen); erbt Farben und Zustände vom Sekundär-Button
    style.configure("Icon.TButton", font=f["heading"], padding=(6, 0))
    # Primär-Button
    hover = _blend("#FFFFFF", c["primary"], 0.14)
    dimmed = _blend(c["primary"], c["bg"], 0.55)
    style.configure("Primary.TButton", background=c["primary"], foreground=c["on_primary"], font=f["semibold"],
                    padding=(18, 8), relief="raised", borderwidth=1, bordercolor=c["primary"],
                    lightcolor=c["primary"], darkcolor=c["primary"], focuscolor=c["primary"])
    style.map("Primary.TButton", background=[("disabled", dimmed), ("pressed", hover), ("active", hover)],
              foreground=[("disabled", c["on_primary"])],
              bordercolor=[("disabled", dimmed), ("active", hover)],
              lightcolor=[("disabled", dimmed), ("active", hover)], darkcolor=[("disabled", dimmed), ("active", hover)])
    # Bereichs-Buttons der Kopfleiste
    soft = _blend("#FFFFFF", c["head"], 0.06)
    strong = _blend("#FFFFFF", c["head"], 0.10)
    style.configure("Head.Area.TButton", background=c["head"], foreground=c["head_muted"], font=f["body"],
                    padding=(10, 7), relief="flat", borderwidth=0, bordercolor=c["head"], lightcolor=c["head"],
                    darkcolor=c["head"], focuscolor=c["head"])
    style.map("Head.Area.TButton", background=[("active", soft), ("pressed", soft)],
              foreground=[("active", c["head_ink"]), ("pressed", c["head_ink"])],
              bordercolor=[("active", soft)], lightcolor=[("active", soft)], darkcolor=[("active", soft)])
    style.configure("Head.AreaActive.TButton", background=strong, foreground=c["head_ink"], font=f["body"],
                    padding=(10, 7), relief="flat", borderwidth=0, bordercolor=strong, lightcolor=strong,
                    darkcolor=strong, focuscolor=strong)
    style.map("Head.AreaActive.TButton", background=[("active", strong)], bordercolor=[("active", strong)],
              lightcolor=[("active", strong)], darkcolor=[("active", strong)])

    # Felder
    field = dict(fieldbackground=c["surface"], background=c["surface"], foreground=c["ink"],
                 bordercolor=c["line_strong"], lightcolor=c["line_strong"], darkcolor=c["line_strong"],
                 insertcolor=c["ink"], padding=6, selectbackground=c["sel"], selectforeground=c["ink"])
    focus_map = dict(bordercolor=[("focus", c["accent"]), ("disabled", c["line"])],
                     lightcolor=[("focus", c["accent"])], darkcolor=[("focus", c["accent"])],
                     fieldbackground=[("disabled", c["surface2"])], foreground=[("disabled", c["faint"])])
    style.configure("TEntry", **field)
    style.map("TEntry", **focus_map)
    style.configure("TCombobox", arrowcolor=c["muted"], **field)
    combo_map = dict(focus_map)
    combo_map.update(arrowcolor=[("disabled", c["faint"])],
                     background=[("active", c["surface"]), ("readonly", c["surface"])],
                     fieldbackground=[("readonly", c["surface"]), ("disabled", c["surface2"])],
                     selectbackground=[("readonly", c["surface"])], selectforeground=[("readonly", c["ink"])])
    style.map("TCombobox", **combo_map)
    style.configure("TSpinbox", arrowcolor=c["muted"], **field)
    style.map("TSpinbox", **focus_map)
    root.option_add("*TCombobox*Listbox.background", c["surface"])
    root.option_add("*TCombobox*Listbox.foreground", c["ink"])
    root.option_add("*TCombobox*Listbox.selectBackground", c["sel"])
    root.option_add("*TCombobox*Listbox.selectForeground", c["ink"])
    root.option_add("*TCombobox*Listbox.font", f["body"])
    root.option_add("*TCombobox*Listbox.relief", "flat")
    root.option_add("*TCombobox*Listbox.borderWidth", 0)

    # Tabellen
    style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    style.configure("Treeview", background=c["surface"], fieldbackground=c["surface"], foreground=c["ink"],
                    rowheight=28, borderwidth=0, relief="flat", font=f["body"], bordercolor=c["line"],
                    lightcolor=c["surface"], darkcolor=c["surface"])
    style.map("Treeview", background=[("selected", c["sel"])], foreground=[("selected", c["ink"])])
    style.configure("Treeview.Heading", background=c["surface2"], foreground=c["muted"], font=f["badge"],
                    relief="flat", borderwidth=0, padding=(8, 7), bordercolor=c["line"], lightcolor=c["surface2"],
                    darkcolor=c["surface2"])
    style.map("Treeview.Heading", background=[("active", c["surface2"])], foreground=[("active", c["ink"])])

    # Scrollbalken: schmal, ohne Pfeile
    for orient, sticky in (("Vertical", "ns"), ("Horizontal", "ew")):
        name = f"{orient}.TScrollbar"
        style.layout(name, [(f"{orient}.Scrollbar.trough", {
            "sticky": sticky, "children": [(f"{orient}.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})]})])
        style.configure(name, background=c["line_strong"], troughcolor=c["surface2"], bordercolor=c["surface2"],
                        lightcolor=c["line_strong"], darkcolor=c["line_strong"], arrowsize=11, relief="flat",
                        borderwidth=0, gripcount=0)
        style.map(name, background=[("active", c["faint"]), ("pressed", c["faint"])],
                  lightcolor=[("active", c["faint"])], darkcolor=[("active", c["faint"])])

    style.configure("Accent.Horizontal.TProgressbar", background=c["accent"], troughcolor=c["line"],
                    bordercolor=c["line"], lightcolor=c["accent"], darkcolor=c["accent"], thickness=4,
                    borderwidth=0)

    # Statusleiste, Hinweis-Banner, Drawer
    style.configure("Status.TFrame", background=c["surface2"])
    style.configure("Status.TLabel", background=c["surface2"], foreground=c["muted"], font=f["small"])
    style.configure("OkBanner.TFrame", background=c["ok_tint"], bordercolor=c["line"])
    style.configure("OkBanner.TLabel", background=c["ok_tint"], foreground=c["ink"], font=f["semibold"])
    style.configure("OkBanner.Ok.TLabel", background=c["ok_tint"], foreground=c["ok"], font=f["semibold"])
    style.configure("Drawer.TFrame", background=c["bg"])
    style.configure("DrawerHead.TLabel", background=c["bg"], foreground=c["ink"], font=f["heading"])
    style.configure("DrawerSub.TLabel", background=c["bg"], foreground=c["muted"], font=f["body"])
    style.configure("DrawerClose.TButton", background=c["bg"], foreground=c["muted"], font=f["heading"],
                    padding=(6, 0), relief="flat", borderwidth=0, bordercolor=c["bg"], lightcolor=c["bg"],
                    darkcolor=c["bg"], focuscolor=c["bg"])
    style.map("DrawerClose.TButton", background=[("active", c["bg"])], foreground=[("active", c["ink"])])
    _apply_bar_styles(style)
    style.configure("Line.TFrame", background=c["line"])
    style.configure("LineStrong.TFrame", background=c["line_strong"])
    style.configure("TSeparator", background=c["line"])
    style.configure("TPanedwindow", background=c["bg"])
    style.configure("Sash", sashthickness=8, gripcount=0, background=c["bg"], bordercolor=c["bg"],
                    lightcolor=c["bg"], darkcolor=c["bg"])
    style.configure("TLabelframe", background=c["bg"], bordercolor=c["line"], lightcolor=c["line"],
                    darkcolor=c["line"])
    style.configure("TLabelframe.Label", background=c["bg"], foreground=c["ink"], font=f["semibold"])
    style.configure("TNotebook", background=c["bg"])

    # Klassische tk-Widgets, die später entstehen
    for pattern, options in (
        ("*Frame.background", c["bg"]), ("*Label.background", c["bg"]), ("*Label.foreground", c["ink"]),
        ("*Toplevel.background", c["bg"]), ("*LabelFrame.background", c["bg"]), ("*LabelFrame.foreground", c["ink"]),
        ("*Checkbutton.background", c["bg"]), ("*Checkbutton.foreground", c["ink"]),
        ("*Checkbutton.activeBackground", c["bg"]), ("*Checkbutton.selectColor", c["surface"]),
        ("*Radiobutton.background", c["bg"]), ("*Radiobutton.foreground", c["ink"]),
        ("*Radiobutton.activeBackground", c["bg"]), ("*Radiobutton.selectColor", c["surface"]),
        ("*Entry.background", c["surface"]), ("*Entry.foreground", c["ink"]), ("*Entry.insertBackground", c["ink"]),
        ("*Text.background", c["surface"]), ("*Text.foreground", c["ink"]), ("*Text.insertBackground", c["ink"]),
        ("*Listbox.background", c["surface"]), ("*Listbox.foreground", c["ink"]),
        ("*Button.background", c["surface2"]), ("*Button.foreground", c["ink"]),
        ("*Button.activeBackground", c["sel"]), ("*Button.activeForeground", c["ink"]),
        ("*Menu.background", c["surface"]), ("*Menu.foreground", c["ink"]),
    ):
        root.option_add(pattern, options)


def _apply_bar_styles(style: ttk.Style) -> None:
    """Aktionsleiste unten (immer dunkel, Grund ``head``) mit Messing-Hauptaktion."""
    c, f = _colors, FONTS
    head, ink, muted, brass = c["head"], c["head_ink"], c["head_muted"], c["brass"]
    ok = c["ok"] if _dark else "#82988A"
    dark_text = "#192A38"
    style.configure("Bar.TFrame", background=head)
    style.configure("Bar.TLabel", background=head, foreground=ink, font=f["body"])
    style.configure("Bar.Muted.TLabel", background=head, foreground=muted, font=f["body"])
    style.configure("Bar.Warn.TLabel", background=head, foreground=brass, font=f["body"])
    style.configure("Bar.Err.TLabel", background=head, foreground="#E08A84", font=f["body"])
    # Halbfett: Salbei auf Midnight liegt knapp an der Kontrastgrenze und wirkte in normaler Stärke blass
    style.configure("Bar.Ok.TLabel", background=head, foreground=ok, font=f["semibold"])
    style.configure("Bar.Link.TButton", background=head, foreground=ink, font=f["body"], relief="flat",
                    borderwidth=0, padding=(0, 2), focuscolor=head, bordercolor=head, lightcolor=head, darkcolor=head)
    style.map("Bar.Link.TButton", background=[("active", head), ("pressed", head)],
              foreground=[("disabled", muted), ("active", ink)], font=[("active", f["link"])])
    # gefüllt: bereit, weiter
    hover = _blend("#FFFFFF", brass, 0.22)
    dim = _blend(brass, head, 0.32)
    style.configure("Brass.TButton", background=brass, foreground=dark_text, font=f["semibold"], padding=(20, 9),
                    relief="raised", borderwidth=1, bordercolor=brass, lightcolor=brass, darkcolor=brass,
                    focuscolor=brass, anchor="center")
    style.map("Brass.TButton", background=[("disabled", dim), ("pressed", hover), ("active", hover)],
              foreground=[("disabled", muted)], bordercolor=[("disabled", dim), ("active", hover)],
              lightcolor=[("disabled", dim), ("active", hover)], darkcolor=[("disabled", dim), ("active", hover)])
    # Kontur: geht, aber es ist noch etwas offen
    tint = _blend(brass, head, 0.14)
    faded = _blend(brass, head, 0.4)
    style.configure("BrassOutline.TButton", background=head, foreground=brass, font=f["semibold"], padding=(20, 9),
                    relief="raised", borderwidth=1, bordercolor=brass, lightcolor=head, darkcolor=head,
                    focuscolor=head, anchor="center")
    style.map("BrassOutline.TButton", background=[("disabled", head), ("pressed", tint), ("active", tint)],
              foreground=[("disabled", faded)], bordercolor=[("disabled", faded)],
              lightcolor=[("pressed", tint), ("active", tint)], darkcolor=[("pressed", tint), ("active", tint)])
    # sekundär auf dunkel
    soft = _blend("#FFFFFF", head, 0.08)
    style.configure("Bar.TButton", background=head, foreground=ink, font=f["medium"], padding=(16, 9),
                    relief="raised", borderwidth=1, bordercolor=muted, lightcolor=head, darkcolor=head,
                    focuscolor=head, anchor="center")
    style.map("Bar.TButton", background=[("disabled", head), ("pressed", soft), ("active", soft)],
              foreground=[("disabled", muted)], bordercolor=[("active", ink), ("disabled", _blend(muted, head, 0.5))],
              lightcolor=[("pressed", soft), ("active", soft)], darkcolor=[("pressed", soft), ("active", soft)])
    style.configure("Accent.Bar.Horizontal.TProgressbar", background=brass, troughcolor=_blend("#FFFFFF", head, 0.14),
                    bordercolor=head, lightcolor=brass, darkcolor=brass, thickness=4, borderwidth=0)


_LEGACY = {
    "Frame": {"background": "bg"}, "Toplevel": {"background": "bg"}, "Label": {"background": "bg", "foreground": "ink"},
    "LabelFrame": {"background": "bg", "foreground": "ink"},
    "Checkbutton": {"background": "bg", "foreground": "ink", "activebackground": "bg", "selectcolor": "surface"},
    "Radiobutton": {"background": "bg", "foreground": "ink", "activebackground": "bg", "selectcolor": "surface"},
    "Entry": {"background": "surface", "foreground": "ink", "insertbackground": "ink"},
    "Text": {"background": "surface", "foreground": "ink", "insertbackground": "ink"},
    "Listbox": {"background": "surface", "foreground": "ink"},
    "Button": {"background": "surface2", "foreground": "ink", "activebackground": "sel", "activeforeground": "ink"},
}


def _recolor_tree(widget: tk.Misc) -> None:
    """Auffangnetz: noch nicht registrierte klassische tk-Widgets bekommen die Grundfarben des Themas."""
    options = _LEGACY.get(widget.winfo_class())
    if options and not isinstance(widget, ttk.Widget):
        _apply_registered_one(widget, options)
    if widget.winfo_class() == "TCombobox":
        try:  # schon erzeugte Auswahlliste umfärben
            popdown = widget.tk.call("ttk::combobox::PopdownWindow", str(widget))
            listbox = f"{popdown}.f.l"
            widget.tk.call(listbox, "configure", "-background", _colors["surface"], "-foreground", _colors["ink"],
                           "-selectbackground", _colors["sel"], "-selectforeground", _colors["ink"])
        except tk.TclError:
            pass
    for child in widget.winfo_children():
        _recolor_tree(child)


# --- Titelleiste (Windows 11) -----------------------------------------------------------------

def _colorref(color: str) -> int:
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return r | (g << 8) | (b << 16)


def color_titlebar(window: tk.Misc) -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id()) or window.winfo_id()
        dwm = ctypes.windll.dwmapi

        def set_attr(attribute: int, value: int) -> None:
            data = wintypes.DWORD(value)
            dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attribute, ctypes.byref(data), ctypes.sizeof(data))

        set_attr(20, 1)  # dunkle Titelleiste (Kopfleiste ist in beiden Themen dunkel)
        set_attr(35, _colorref(_colors["head"]))  # DWMWA_CAPTION_COLOR
        set_attr(36, _colorref(_colors["head_ink"]))  # DWMWA_TEXT_COLOR
    except Exception:  # pragma: no cover - ältere Windows-Versionen kennen die Attribute nicht
        pass


# --- Öffentliche Steuerung -----------------------------------------------------------------------

def init(root: tk.Misc, mode: str = "system") -> None:
    global _root, _colors, _dark, _mode_request
    register_private_fonts()
    _root, _mode_request = root, mode
    resolved = resolve_mode(mode)
    _dark = resolved == "dark"
    _colors = dict(DARK if _dark else LIGHT)
    _pick_fonts(root)
    _apply_styles(root)
    color_titlebar(root)


def set_mode(mode: str) -> None:
    """Thema live wechseln ("system", "light" oder "dark")."""
    global _colors, _dark, _mode_request
    if _root is None:
        return
    _mode_request = mode
    resolved = resolve_mode(mode)
    if (resolved == "dark") == _dark:
        return
    _dark = resolved == "dark"
    _colors = dict(DARK if _dark else LIGHT)
    _apply_styles(_root)
    _recolor_tree(_root)
    _registered[:] = [(w, o) for w, o in _registered if _alive(w)]
    for widget, options in _registered:
        _apply_registered_one(widget, options)
    color_titlebar(_root)
    for callback in list(_callbacks):
        try:
            callback()
        except tk.TclError:
            pass


def _alive(widget: tk.Misc) -> bool:
    try:
        return bool(widget.winfo_exists())
    except tk.TclError:
        return False


def image(name: str) -> ImageTk.PhotoImage:
    """Markenbild aus assets/brand ("logo-dunkel", "logo-hell", "signet-256"); die Referenz bleibt gecacht."""
    if name not in _images:
        path = ASSETS / "brand" / (name if name.endswith((".png", ".ico")) else name + ".png")
        _images[name] = ImageTk.PhotoImage(Image.open(path))
    return _images[name]


def card(parent: tk.Misc, title: Optional[str] = None, padding=(14, 10)) -> Tuple[ttk.Frame, ttk.Frame]:
    """Karte mit 1-px-Kontur: (outer, inner). In ``inner`` gehören Widgets mit "Card."-Styles."""
    outer = ttk.Frame(parent, style="Line.TFrame", padding=1)
    face = ttk.Frame(outer, style="Card.TFrame")
    face.pack(fill="both", expand=True)
    px, py = padding
    if title:
        ttk.Label(face, text=title, style="Card.Title.TLabel").pack(anchor="w", padx=14, pady=(12, 0))
    inner = ttk.Frame(face, style="Card.TFrame", padding=(px, py, px, py + 4 if title else py))
    inner.pack(fill="both", expand=True)
    return outer, inner


class EmptyState(tk.Canvas):
    """Leerer Zustand: Symbol aus einfachen Linien, Titel und Text, mittig; optional gestrichelter Rahmen."""

    def __init__(self, parent: tk.Misc, icon: str = "file", title: str = "", text: str = "", dashed: bool = False,
                 surface: str = "surface") -> None:
        super().__init__(parent, highlightthickness=0, borderwidth=0, background=_colors[surface], height=200)
        self.icon, self.title, self.text, self.dashed, self.surface = icon, title, text, dashed, surface
        self.bind("<Configure>", lambda _e: self.redraw())
        on_theme_change(self.redraw)

    def redraw(self) -> None:
        if not _alive(self):
            return
        c = _colors
        self.configure(background=c[self.surface])
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 20 or h < 20:
            return
        if self.dashed:
            self.create_rectangle(1, 1, w - 2, h - 2, outline=c["line_strong"], dash=(6, 4), width=1)
        wrap = max(160, min(380, w - 80))
        title_id = self.create_text(0, 0, text=self.title, font=FONTS["semibold"], fill=c["ink"], anchor="n")
        text_id = self.create_text(0, 0, text=self.text, font=FONTS["body"], fill=c["muted"], anchor="n",
                                   width=wrap, justify="center")
        icon_h, gap = 56, 12
        t_box, x_box = self.bbox(title_id), self.bbox(text_id)
        total = icon_h + gap + (t_box[3] - t_box[1]) + 8 + ((x_box[3] - x_box[1]) if self.text else 0)
        top = max(8, (h - total) // 2)
        cx = w // 2
        self._draw_icon(cx - 28, top)
        y = top + icon_h + gap
        self.coords(title_id, cx, y)
        y += (t_box[3] - t_box[1]) + 8
        self.coords(text_id, cx, y)

    def _draw_icon(self, x: int, y: int) -> None:
        c = _colors
        line = dict(fill=c["muted"], width=1.6, joinstyle="round", capstyle="round")
        accent = dict(fill=c["accent"], width=1.6, capstyle="round")
        if self.icon == "people":
            self.create_oval(x + 12, y + 8, x + 28, y + 24, outline=c["muted"], width=1.6)
            self.create_arc(x + 4, y + 30, x + 36, y + 62, start=0, extent=180, style="arc", outline=c["muted"],
                            width=1.6)
            self.create_oval(x + 34, y + 14, x + 46, y + 26, outline=c["accent"], width=1.6)
            self.create_arc(x + 30, y + 32, x + 54, y + 56, start=0, extent=180, style="arc", outline=c["accent"],
                            width=1.6)
        elif self.icon == "check":
            self.create_oval(x + 6, y + 6, x + 50, y + 50, outline=c["muted"], width=1.6)
            self.create_line(x + 17, y + 29, x + 25, y + 37, x + 40, y + 20, **accent)
        else:  # file
            self.create_line(x + 14, y + 6, x + 34, y + 6, x + 44, y + 16, x + 44, y + 50, x + 14, y + 50, x + 14, y + 6,
                             **line)
            self.create_line(x + 34, y + 6, x + 34, y + 16, x + 44, y + 16, **line)
            for i, end in enumerate((38, 38, 38, 32)):
                yy = y + 26 + i * 5
                self.create_line(x + 20, yy, x + end, yy, **accent)


# --- Tooltip, Info-Symbol, Ablage-Überlagerung ----------------------------------------------------

class Tooltip:
    """Kleiner Hinweis nach ~400 ms Verweilen über ``widget``; bleibt stehen, folgt der Maus nicht.

    ``text`` ist ein String oder eine Funktion, die den Text (oder ``None`` = nichts zeigen) liefert.
    """

    DELAY = 400

    def __init__(self, widget: tk.Misc, text) -> None:
        self.widget, self.text = widget, text
        self._job: Optional[str] = None
        self._window: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Motion>", self._on_motion, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")
        widget.bind("<Destroy>", self.hide, add="+")

    def _current(self) -> Optional[str]:
        return self.text() if callable(self.text) else self.text

    def _schedule(self, _event=None) -> None:
        if self._job is None and self._window is None:
            self._job = self.widget.after(self.DELAY, self._show)

    def _on_motion(self, _event=None) -> None:
        if self._window is not None:
            if not self._current():
                self.hide()
        else:
            self._schedule()

    def _show(self) -> None:
        self._job = None
        text = self._current()
        if not text or self._window is not None:
            return
        try:
            x, y = self.widget.winfo_pointerxy()
            c = _colors
            window = tk.Toplevel(self.widget)
            window.withdraw()
            window.overrideredirect(True)
            try:
                window.attributes("-topmost", True)
            except tk.TclError:
                pass
            frame = tk.Frame(window, background=c["line_strong"], padx=1, pady=1)
            frame.pack()
            tk.Label(frame, text=text, background=c["surface2"], foreground=c["ink"], font=FONTS["small"],
                     justify="left", wraplength=320, padx=9, pady=5).pack()
            window.update_idletasks()
            width, height = window.winfo_reqwidth(), window.winfo_reqheight()
            sw, sh = window.winfo_screenwidth(), window.winfo_screenheight()
            left = min(x + 12, sw - width - 4)
            top = y + 20 if y + 20 + height < sh else y - height - 12
            window.geometry(f"+{max(0, left)}+{max(0, top)}")
            window.deiconify()
            self._window = window
        except tk.TclError:
            self._window = None

    def hide(self, _event=None) -> None:
        if self._job is not None:
            try:
                self.widget.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        if self._window is not None:
            try:
                self._window.destroy()
            except tk.TclError:
                pass
            self._window = None


def info_icon(parent: tk.Misc, text: str, surface_prefix: str = "Card.") -> ttk.Label:
    """„ⓘ“ in gedämpfter Farbe, mit Tooltip. Der Aufrufer platziert das Label."""
    label = ttk.Label(parent, text="ⓘ", style=f"{surface_prefix}Muted.TLabel", cursor="question_arrow")
    Tooltip(label, text)
    return label


class DropOverlay(tk.Canvas):
    """Ablage-Überlagerung: gestrichelter Rahmen, Symbol, Titel und Text über dem ganzen Inhaltsbereich."""

    TITLE = "Loslassen, um Noten hinzuzufügen"
    TEXT = "PDFs, Bilder oder ganze Ordner"

    def __init__(self, parent: tk.Misc) -> None:
        super().__init__(parent, highlightthickness=0, borderwidth=0, background=_colors["accent_tint"])
        self.bind("<Configure>", lambda _e: self.redraw())
        on_theme_change(self.redraw)

    def show(self) -> None:
        self.place(x=0, y=0, relwidth=1, relheight=1)
        self.tk.call("raise", str(self))  # Canvas.lift() würde Zeichnungen meinen
        self.redraw()

    def hide(self) -> None:
        self.place_forget()

    def redraw(self) -> None:
        if not _alive(self):
            return
        c = _colors
        self.configure(background=c["accent_tint"])
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 60 or h < 60:
            return
        self.create_rectangle(18, 18, w - 18, h - 18, outline=c["accent"], dash=(10, 6), width=2)
        cx, cy = w // 2, h // 2 - 50
        # Blatt mit Pfeil nach unten
        self.create_line(cx - 30, cy - 46, cx + 10, cy - 46, cx + 30, cy - 26, cx + 30, cy + 20, cx - 30, cy + 20,
                         cx - 30, cy - 46, fill=c["accent"], width=3, joinstyle="round", capstyle="round")
        self.create_line(cx + 10, cy - 46, cx + 10, cy - 26, cx + 30, cy - 26, fill=c["accent"], width=3,
                         joinstyle="round")
        self.create_line(cx, cy - 16, cx, cy + 40, fill=c["accent"], width=4, capstyle="round")
        self.create_line(cx - 14, cy + 26, cx, cy + 42, cx + 14, cy + 26, fill=c["accent"], width=4,
                         joinstyle="round", capstyle="round")
        self.create_text(cx, cy + 82, text=self.TITLE, font=FONTS["display"], fill=c["ink"], anchor="n")
        self.create_text(cx, cy + 122, text=self.TEXT, font=FONTS["body"], fill=c["muted"], anchor="n")
