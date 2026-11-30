"""Einstiegspunkt für PyInstaller (``pdf_notes/__main__.py`` nutzt relative Imports).

Prüfmodus für den Build (ohne Fenster, Ergebnis landet in einer Datei, da die
.exe keine Konsole hat):  PDF-Notes.exe --selftest <pdf> <exportordner> <logdatei>
"""

import sys
import traceback


def selftest(pdf: str, export_dir: str, log_path: str) -> int:
    with open(log_path, "w", encoding="utf-8") as log:
        try:
            from pdf_notes.core import extract_from_pdf
            from pdf_notes.ocr import configure_ocr

            log.write(f"ocr: {configure_ocr()}\n")
            analyses = extract_from_pdf(pdf, page_limit=4, export_dir=export_dir, group_by_title=True)
            for analysis in analyses:
                log.write(f"{analysis.page_number}: {analysis.output_name} ({analysis.source})\n")

            # Oberfläche: alle Module laden und ein Vorschaubild erzeugen (unsichtbares Fenster).
            import tkinter as tk

            from PIL import Image, ImageTk

            import pdf_notes.gui  # noqa: F401

            from pdf_notes import dnd

            root = dnd.create_root()
            root.withdraw()
            ImageTk.PhotoImage(Image.new("RGB", (4, 4)), master=root)
            if not dnd.supported(root):
                raise RuntimeError("Drag & Drop (tkdnd aus tkinterdnd2) fehlt im Paket")
            root.drop_target_register(dnd.DND_FILES)
            root.destroy()
            log.write("gui: ok\n")
            log.write("dnd: ok\n")

            from pdf_notes.sources import HEIC_SUPPORTED

            if not HEIC_SUPPORTED:
                raise RuntimeError("HEIC-Unterstützung (pillow-heif) fehlt im Paket")
            log.write("heic: ok\n")
            log.write("OK\n")
            return 0
        except Exception:
            log.write(traceback.format_exc())
            return 1


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--selftest":
        sys.exit(selftest(*sys.argv[2:]))
    from pdf_notes.gui import main

    main()
