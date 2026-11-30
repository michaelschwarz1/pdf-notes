"""Drag & Drop von Dateien und Ordnern ins Fenster (tkdnd über ``tkinterdnd2``).

Fehlt das Paket oder lässt sich die tkdnd-Bibliothek nicht laden, läuft die App ohne Drag & Drop weiter;
die Oberfläche blendet dann alle Hinweise wie „hierher ziehen“ aus (``PdfNotesApp.dnd_enabled``).
"""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from typing import Callable, Dict, List

try:
    from tkinterdnd2 import COPY, DND_FILES, REFUSE_DROP, TkinterDnD
except ImportError:  # pragma: no cover - abhängig von der Installation
    TkinterDnD = None
    COPY, DND_FILES, REFUSE_DROP = "copy", "DND_Files", "refuse_drop"

Handler = Callable[[object], str]


def create_root() -> tk.Tk:
    """Hauptfenster mit geladenem tkdnd, sonst ein normales ``tk.Tk``."""
    if TkinterDnD is not None:
        try:
            return TkinterDnD.Tk()
        except (tk.TclError, RuntimeError):  # z. B. tkdnd-Binärdatei fehlt im Paket
            pass
    return tk.Tk()


def supported(root: tk.Misc) -> bool:
    return TkinterDnD is not None and isinstance(root, TkinterDnD.Tk)


def parse_paths(tcl: tk.Misc, data: str) -> List[Path]:
    """Die Drop-Daten sind eine Tcl-Liste: Pfade mit Leerzeichen stehen in geschweiften Klammern."""
    return [Path(item) for item in tcl.tk.splitlist(data) if item]


def make_handlers(tcl: tk.Misc, can_drop: Callable[[], bool], on_enter: Callable[[], None],
                  on_leave: Callable[[], None], on_drop: Callable[[List[Path]], None],
                  on_refused: Callable[[], None] = lambda: None) -> Dict[str, Handler]:
    """Die vier tkdnd-Ereignisse. Rückgabewert ist jeweils die Aktion, die der Mauszeiger anzeigt."""

    def enter(_event) -> str:
        if not can_drop():
            on_refused()
            return REFUSE_DROP
        on_enter()
        return COPY

    def position(_event) -> str:
        return COPY if can_drop() else REFUSE_DROP

    def leave(_event) -> str:
        on_leave()
        return COPY

    def drop(event) -> str:
        on_leave()
        if not can_drop():
            on_refused()
            return REFUSE_DROP
        paths = parse_paths(tcl, event.data)
        # Erst nach dem Drop verarbeiten: Ordner einlesen kann dauern, und solange der Handler läuft,
        # wartet auch der Explorer auf das Ende des Ziehens.
        tcl.after_idle(lambda: on_drop(paths))
        return COPY

    return {"<<DropEnter>>": enter, "<<DropPosition>>": position, "<<DropLeave>>": leave, "<<Drop>>": drop}


def attach(root: tk.Misc, **callbacks) -> bool:
    """Das ganze Fenster als Ablagefläche für Dateien anmelden. ``True``, wenn Drag & Drop aktiv ist.

    Windows reicht einen Drop über einem Kind-Widget an das nächste angemeldete Elternfenster weiter,
    deshalb genügt die Anmeldung des Hauptfensters.
    """
    if not supported(root):
        return False
    try:
        root.drop_target_register(DND_FILES)
        for sequence, handler in make_handlers(root, **callbacks).items():
            root.dnd_bind(sequence, handler)
    except tk.TclError:  # pragma: no cover - tkdnd geladen, aber Anmeldung scheitert
        return False
    return True
