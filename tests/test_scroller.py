"""Tests für den scrollbaren Bereich des Prüfberichts."""

import tkinter as tk
import tkinter.ttk as ttk
import unittest

from pdf_notes.export_tab import _Scroller


class ScrollerTests(unittest.TestCase):
    def test_scroll_to_bringt_zeile_nach_oben(self) -> None:
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("kein Display")
        try:
            root.geometry("300x100")
            scroller = _Scroller(root)
            scroller.pack(fill="both", expand=True)
            lines = []
            for i in range(30):
                line = ttk.Frame(scroller.inner, height=40)
                line.pack(fill="x")
                lines.append(line)
            root.update()
            scroller.scroll_to(lines[10])
            root.update()
            self.assertAlmostEqual(scroller.canvas.canvasy(0), lines[10].winfo_y(), delta=2)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
