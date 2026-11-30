"""Drag & Drop: Pfade aus den tkdnd-Daten lesen und die Ereignis-Handler."""

import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace

from pdf_notes import dnd


class FakeTcl:
    """Tcl-Interpreter ohne Fenster; ``after_idle`` führt sofort aus."""

    def __init__(self):
        self.tk = tk.Tcl().tk

    def after_idle(self, callback):
        callback()


class ParsePathsTest(unittest.TestCase):
    def test_paths_with_spaces_and_umlauts(self):
        data = r"{C:/Noten/Mein Heimatland.pdf} C:/Noten/Abendrot.pdf {D:/Fotos/Böhmischer Traum}"
        self.assertEqual(dnd.parse_paths(FakeTcl(), data), [
            Path("C:/Noten/Mein Heimatland.pdf"), Path("C:/Noten/Abendrot.pdf"), Path("D:/Fotos/Böhmischer Traum")])

    def test_empty(self):
        self.assertEqual(dnd.parse_paths(FakeTcl(), ""), [])


class HandlerTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.allowed = True
        self.handlers = dnd.make_handlers(
            FakeTcl(), can_drop=lambda: self.allowed, on_enter=lambda: self.calls.append("enter"),
            on_leave=lambda: self.calls.append("leave"), on_drop=lambda paths: self.calls.append(paths),
            on_refused=lambda: self.calls.append("refused"))

    def test_drop_adds_paths_and_hides_overlay(self):
        self.assertEqual(self.handlers["<<DropEnter>>"](None), dnd.COPY)
        self.assertEqual(self.handlers["<<DropPosition>>"](None), dnd.COPY)
        action = self.handlers["<<Drop>>"](SimpleNamespace(data="{C:/A B/x.pdf}"))
        self.assertEqual(action, dnd.COPY)
        self.assertEqual(self.calls, ["enter", "leave", [Path("C:/A B/x.pdf")]])

    def test_refused_while_busy(self):
        self.allowed = False
        self.assertEqual(self.handlers["<<DropEnter>>"](None), dnd.REFUSE_DROP)
        self.assertEqual(self.handlers["<<DropPosition>>"](None), dnd.REFUSE_DROP)
        self.assertEqual(self.handlers["<<Drop>>"](SimpleNamespace(data="C:/x.pdf")), dnd.REFUSE_DROP)
        self.assertEqual(self.calls, ["refused", "leave", "refused"])

    def test_leave_hides_overlay(self):
        self.handlers["<<DropEnter>>"](None)
        self.handlers["<<DropLeave>>"](None)
        self.assertEqual(self.calls, ["enter", "leave"])


class AttachTest(unittest.TestCase):
    def test_plain_tk_has_no_dnd(self):
        self.assertFalse(dnd.supported(tk.Tcl()))

    def test_root_with_tkdnd_registers(self):
        if dnd.TkinterDnD is None:
            self.skipTest("tkinterdnd2 nicht installiert")
        try:
            root = dnd.create_root()
        except tk.TclError:
            self.skipTest("kein Bildschirm")
        try:
            root.withdraw()
            self.assertTrue(dnd.supported(root))
            self.assertTrue(dnd.attach(root, can_drop=lambda: True, on_enter=lambda: None,
                                       on_leave=lambda: None, on_drop=lambda paths: None))
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
