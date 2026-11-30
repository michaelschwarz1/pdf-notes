"""Prüfen während der Analyse: PyMuPDF-Sperre, Stücke einzeln übernehmen, Schritte und Sperren."""

import tempfile
import threading
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

import fitz

from pdf_notes import fitzlock, ocr
from pdf_notes.core import DocumentResult, PageScan, classify_pages
from pdf_notes.layout import analyze_words
from pdf_notes.memory import CorrectionMemory
from pdf_notes.ocr import OcrWord
from pdf_notes.settings import Settings
from pdf_notes.sources import Source


def make_pdf(path: Path, title: str, pages: int = 2) -> Path:
    """PDF mit eingebettetem Text: Kopfzeile "<Titel> / 1. Trompete" auf jeder Seite."""
    document = fitz.open()
    for _ in range(pages):
        page = document.new_page()
        page.insert_text((40, 40), f"{title}", fontsize=18)
        page.insert_text((400, 40), "1. Trompete", fontsize=12)
    document.save(path)
    document.close()
    return path


def scan_of(words, index):
    return PageScan(analyze_words([OcrWord(t, x, 10, x + 10 * len(t), 30, 90) for t, x in words]), page_index=index)


def make_result(title: str, pages) -> DocumentResult:
    scans = [scan_of(words, i) for i, words in enumerate(pages)]
    return DocumentResult(Source([Path(f"{title}.pdf")], title), scans, title, classify_pages(scans, title),
                          content_key=title)


TRUMPET = [("Polka", 300), ("1.", 10), ("Trompete", 40)]
UNREADABLE = [("xq", 10)]


class FitzLockTests(unittest.TestCase):
    def test_lock_is_reentrant(self):
        with fitzlock.FITZ_LOCK:
            with fitzlock.FITZ_LOCK:
                pass

    def test_render_region_uses_lock(self):
        class Counting:
            entered = 0

            def __enter__(self):
                Counting.entered += 1

            def __exit__(self, *exc):
                return False

        document = fitz.open()
        page = document.new_page()
        with mock.patch.object(ocr, "FITZ_LOCK", Counting()):
            ocr.render_region(page, 0.0, 0.5, dpi=40)
            ocr.staff_lines_horizontal(page)
        self.assertEqual(Counting.entered, 2)
        document.close()

    def test_render_waits_for_lock(self):
        document = fitz.open()
        page = document.new_page()
        done = threading.Event()

        def render():
            ocr.render_region(page, dpi=40)
            done.set()

        with fitzlock.FITZ_LOCK:
            thread = threading.Thread(target=render, daemon=True)
            thread.start()
            self.assertFalse(done.wait(0.3))  # gesperrt, solange ein anderer Thread PyMuPDF benutzt
        self.assertTrue(done.wait(5))
        document.close()


_SHARED: dict = {}


def tearDownModule():
    root = _SHARED.pop("root", None)
    if root is not None:
        root.destroy()
    _SHARED.clear()


class AppTestCase(unittest.TestCase):
    """Das Farbschema (design) hält Bilder des ersten Tk-Roots: eine App für alle Tests dieser Datei."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        if "app" not in _SHARED:
            try:
                root = tk.Tk()
            except tk.TclError:
                self.skipTest("kein Display")
            from pdf_notes import gui

            _SHARED["root"] = root
            _SHARED["save"] = mock.patch.object(gui, "save_settings")
            _SHARED["save"].start()
            settings = Settings(ocr_if_empty=False, use_cache=False, output_dir=self.tmp.name)
            _SHARED["app"] = gui.PdfNotesApp(root, settings, CorrectionMemory(Path(self.tmp.name) / "c.json"))
        self.root, self.app = _SHARED["root"], _SHARED["app"]
        app = self.app
        self.addCleanup(app.review.close_documents)  # Windows: geöffnete PDFs ließen sich sonst nicht löschen
        app.busy = app.analyzing = False  # Zustand zurücksetzen
        app.clear_files()
        app.review.reset()
        app.result_index = {}
        app.show_step(1)
        app.set_analyzing(False)

    def pump(self, until, timeout=60.0):
        end = time.time() + timeout
        while not until():
            self.root.update()
            self.assertLess(time.time(), end, "Zeitüberschreitung")
            time.sleep(0.01)


class ReviewAddResultTests(AppTestCase):
    def test_add_result_keeps_filter_selection_and_search(self):
        review = self.app.review
        review.add_result(make_result("Polka", [TRUMPET, UNREADABLE]))
        self.assertEqual(review.doc, 0)
        self.assertIsNotNone(review.current)
        review.set_filter("review")
        review.search_var.set("2")
        review._placeholder = False
        selected = review.current
        review.add_result(make_result("Marsch", [UNREADABLE, TRUMPET]))
        self.assertEqual(len(review.results), 2)
        self.assertEqual(review.filter_var.get(), "review")
        self.assertEqual(review.search_var.get(), "2")
        self.assertEqual(review.current, selected)
        self.assertEqual(review.doc, 0)
        self.assertEqual(review.review_count(), sum(review._doc_review(d) for d in (0, 1)))
        self.assertEqual(len(review.doc_box.cget("values")), 2)

    def test_reset_clears_everything(self):
        review = self.app.review
        review.add_result(make_result("Polka", [TRUMPET, UNREADABLE]))
        review.reset()
        self.assertEqual(review.results, [])
        self.assertIsNone(review.current)
        self.assertEqual(review.tree.get_children(), ())
        self.assertEqual(review.filter_var.get(), "all")


class StepLockTests(AppTestCase):
    def test_step_two_open_step_three_locked_while_analyzing(self):
        app = self.app
        self.assertTrue(app.step_bar.locked[2])
        app.set_analyzing(True)
        self.assertTrue(app.step_bar.locked[2])  # noch kein Stück
        app._piece_done("a", make_result("Polka", [TRUMPET, UNREADABLE]))
        self.assertFalse(app.step_bar.locked[2])
        self.assertTrue(app.step_bar.locked[3])
        self.assertEqual(app.step_bar.badges[2], ("⚠ 1", "warn"))
        self.assertEqual(app.result_index, {"a": 0})
        self.assertEqual(app.current_step, 1)  # kein automatischer Wechsel
        app.show_step(3)
        self.assertEqual(app.current_step, 1)
        app.show_step(2)
        self.assertEqual(app.current_step, 2)
        self.assertEqual(str(app.step_button(2).cget("state")), "disabled")
        self.assertIn("läuft", str(app.step_button(2).cget("text")))
        self.assertEqual(str(app._bar_back[2].cget("state")), "normal")  # zurück zu Schritt 1 geht
        self.assertTrue(app.working)
        self.assertFalse(app.busy)
        app.set_analyzing(False)
        self.assertFalse(app.step_bar.locked[3])
        self.assertEqual(str(app.step_button(2).cget("state")), "normal")

    def test_busy_and_analyzing_are_independent(self):
        app = self.app
        app.set_analyzing(True)
        app.set_busy(True)
        app.set_busy(False)  # Drehen/Export fertig: die Analyse bleibt gesperrt
        self.assertTrue(app.analyzing)
        self.assertEqual(str(app.step_button(1).cget("state")), "disabled")
        app.set_analyzing(False)
        app.set_busy(True)
        app.set_analyzing(False)
        self.assertTrue(app.busy)

    def test_rotation_blocked_during_analysis(self):
        app = self.app
        app.set_analyzing(True)
        app._piece_done("a", make_result("Polka", [TRUMPET]))
        self.assertFalse(app.review._rotatable())
        self.assertEqual(app.review._rotate_hint("Drehen"), "Nach der Analyse möglich")


class SmokeTest(AppTestCase):
    def test_analysis_delivers_pieces_one_by_one(self):
        app = self.app
        folder = Path(self.tmp.name) / "noten"
        folder.mkdir()
        good = [make_pdf(folder / f"stueck{n}.pdf", f"Stueck{n}") for n in (1, 2, 3)]
        bad = folder / "kaputt.pdf"
        bad.write_text("kein PDF", encoding="utf-8")
        app.add_input_paths(good + [bad])
        self.assertEqual(len(app.files.get_children()), 4)
        seen = {}

        original = app._piece_done

        def observe(key, result):
            original(key, result)  # Tk-Thread, direkt nach der Übernahme des ersten Stücks
            if "first" not in seen:
                seen["first"] = (len(app.review.results), app.step_bar.locked[2], app.step_bar.locked[3],
                                 app.current_step, dict(app.result_index))
                app.review.show_preview()  # rendert während der Analyse unter FITZ_LOCK

        with mock.patch.object(app, "_piece_done", observe):
            app.analyze()
            self.assertTrue(app.analyzing)
            self.pump(lambda: not app.analyzing)
        count, locked2, locked3, step, index = seen["first"]
        self.assertGreaterEqual(count, 1)
        self.assertFalse(locked2)
        self.assertTrue(locked3)
        self.assertEqual(step, 1)
        self.assertEqual(len(app.review.results), 3)
        self.assertEqual(len(app.result_index), 3)
        for key, number in app.result_index.items():
            self.assertEqual(app.review.results[number].source.key, key)
        statuses = [app.files.set(key, "status") for key in app.files.get_children()]
        self.assertEqual(sum(s.startswith("✕") for s in statuses), 1)
        self.assertFalse(app.step_bar.locked[3])
        self.assertEqual(app.current_step, 2)  # am Ende zu „Prüfen“, weil der Nutzer noch auf Schritt 1 stand
        self.assertEqual(app.exporter.order, [0, 1, 2])

    def test_no_switch_when_already_reviewing(self):
        app = self.app
        folder = Path(self.tmp.name) / "noten"
        folder.mkdir()
        app.add_input_paths([make_pdf(folder / "a.pdf", "Alpha"), make_pdf(folder / "b.pdf", "Beta")])
        app.analyze()
        self.pump(lambda: bool(app.review.results))
        app.show_step(2)
        self.pump(lambda: not app.analyzing)
        self.assertEqual(app.current_step, 2)
        self.assertEqual(len(app.review.results), 2)


if __name__ == "__main__":
    unittest.main()


class AboutLicenseTests(AppTestCase):
    def _texts(self, widget):
        texts = []
        for child in widget.winfo_children():
            try:
                texts.append(str(child.cget("text")))
            except tk.TclError:
                pass
            texts += self._texts(child)
        return texts

    def test_about_shows_license_and_source(self):
        from pdf_notes import lizenz

        before = set(self.root.winfo_children())
        self.app.show_about()
        dialogs = [w for w in self.root.winfo_children() if w not in before and isinstance(w, tk.Toplevel)]
        self.assertEqual(len(dialogs), 1)
        try:
            texts = "\n".join(self._texts(dialogs[0]))
            self.assertIn(lizenz.quelltext(), texts)
            self.assertIn("Affero", texts)
            self.assertIn("Lizenz anzeigen …", texts)
        finally:
            dialogs[0].destroy()

    def test_license_window_contains_full_text(self):
        window = self.app.show_license()
        try:
            content = self.app.license_text.get("1.0", "end")
            self.assertIn("GNU AFFERO GENERAL PUBLIC LICENSE", content)
            self.assertIn("PyMuPDF", content)
            self.assertEqual(str(self.app.license_text.cget("state")), "disabled")
        finally:
            window.destroy()
