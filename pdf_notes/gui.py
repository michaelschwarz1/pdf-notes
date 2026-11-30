from __future__ import annotations

import queue
import threading
import tkinter as tk
from pathlib import Path
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox

from .core import extract_from_pdf
from .ocr import configure_ocr

SOURCE_LABELS = {
    "kopf": "",
    "seite": " [im Seiteninhalt gefunden]",
    "folgeseite": " [Folgeseite]",
    "besetzung": "",
    "unbekannt": " [nicht erkannt]",
}


class PdfNotesApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("PDF Notes Extractor")
        self.root.geometry("820x560")

        self.pdf_path = tk.StringVar()
        self.output_dir = tk.StringVar(value=str(Path.cwd() / "exports"))
        self.ocr_if_empty = tk.BooleanVar(value=True)
        self.export_format = tk.StringVar(value="pdf")
        self.custom_instruments = tk.StringVar(value="")
        self.group_by_instrument = tk.BooleanVar(value=False)
        self.skip_copies = tk.BooleanVar(value=False)
        self.status_text = tk.StringVar(value="Bereit")
        self.events: "queue.Queue[tuple]" = queue.Queue()

        self._build_ui()
        warning = configure_ocr().warning
        if warning:
            self.status_text.set(warning)

    def _build_ui(self) -> None:
        frame = tk.Frame(self.root, padx=16, pady=16)
        frame.pack(fill="both", expand=True)

        tk.Label(frame, text="PDF-Datei", anchor="w").pack(fill="x")
        row1 = tk.Frame(frame)
        row1.pack(fill="x", pady=(4, 10))
        tk.Entry(row1, textvariable=self.pdf_path, width=70).pack(side="left", fill="x", expand=True)
        tk.Button(row1, text="Öffnen", command=self.choose_pdf).pack(side="left", padx=(8, 0))

        tk.Label(frame, text="Export-Ordner", anchor="w").pack(fill="x")
        row2 = tk.Frame(frame)
        row2.pack(fill="x", pady=(4, 10))
        tk.Entry(row2, textvariable=self.output_dir, width=70).pack(side="left", fill="x", expand=True)
        tk.Button(row2, text="Ordner", command=self.choose_output_dir).pack(side="left", padx=(8, 0))

        tk.Checkbutton(
            frame,
            text="OCR verwenden, falls eingebetteter Text fehlt",
            variable=self.ocr_if_empty,
            onvalue=True,
            offvalue=False,
        ).pack(anchor="w", pady=(0, 10))

        format_row = tk.Frame(frame)
        format_row.pack(fill="x", pady=(0, 10))
        tk.Label(format_row, text="Export-Format", anchor="w").pack(side="left")
        tk.OptionMenu(format_row, self.export_format, "pdf", "png").pack(side="left", padx=(8, 0))
        tk.Checkbutton(
            format_row,
            text="Pro Instrument Ordner erstellen",
            variable=self.group_by_instrument,
            onvalue=True,
            offvalue=False,
        ).pack(side="left", padx=(16, 0))
        tk.Checkbutton(
            format_row,
            text="Kopien derselben Stimme nur einmal",
            variable=self.skip_copies,
            onvalue=True,
            offvalue=False,
        ).pack(side="left", padx=(16, 0))

        tk.Label(frame, text="Optionale Instrumente (kommagetrennt)", anchor="w").pack(fill="x")
        tk.Entry(frame, textvariable=self.custom_instruments).pack(fill="x", pady=(4, 10))

        self.start_button = tk.Button(frame, text="Start verarbeiten", command=self.process_pdf, width=24)
        self.start_button.pack(anchor="w", pady=(8, 12))

        tk.Label(frame, textvariable=self.status_text, anchor="w", fg="blue").pack(fill="x")
        self.log = tk.Text(frame, height=14, wrap="word")
        self.log.pack(fill="both", expand=True, pady=(8, 0))

    def choose_pdf(self) -> None:
        selected = filedialog.askopenfilename(filetypes=[("PDF-Dateien", "*.pdf")])
        if selected:
            self.pdf_path.set(selected)

    def choose_output_dir(self) -> None:
        selected = filedialog.askdirectory()
        if selected:
            self.output_dir.set(selected)

    def process_pdf(self) -> None:
        pdf_path = self.pdf_path.get()
        if not pdf_path:
            messagebox.showwarning("Hinweis", "Bitte wählen Sie zuerst eine PDF-Datei aus.")
            return

        output_dir = Path(self.output_dir.get())
        options = dict(
            ocr_if_empty=self.ocr_if_empty.get(),
            export_dir=output_dir,
            export_format=self.export_format.get(),
            custom_instruments=[v.strip() for v in self.custom_instruments.get().split(",") if v.strip()],
            group_by_instrument=self.group_by_instrument.get(),
            skip_copies=self.skip_copies.get(),
            progress=lambda done, total, step: self.events.put(("progress", f"{step}: {done}/{total}")),
        )
        self.start_button.config(state="disabled")
        self.status_text.set("Verarbeite PDF...")
        self.log.delete("1.0", tk.END)

        def work() -> None:
            try:
                self.events.put(("done", extract_from_pdf(pdf_path, **options), output_dir))
            except Exception as exc:  # pragma: no cover - UI path
                self.events.put(("error", exc))

        threading.Thread(target=work, daemon=True).start()
        self.root.after(100, self._poll_events)

    def _poll_events(self) -> None:
        """Tk darf nur im Hauptthread angefasst werden, daher kommen Ergebnisse über eine Queue."""
        while not self.events.empty():
            event = self.events.get()
            if event[0] == "progress":
                self.status_text.set(event[1])
            elif event[0] == "error":
                self.start_button.config(state="normal")
                self.status_text.set("Fehler")
                messagebox.showerror("Fehler", str(event[1]))
                return
            elif event[0] == "done":
                self._show_results(*event[1:])
                return
        self.root.after(100, self._poll_events)

    def _show_results(self, analyses, output_dir: Path) -> None:
        self.start_button.config(state="normal")
        review = [a for a in analyses if a.needs_review]
        for analysis in analyses:
            marker = "⚠ " if analysis.needs_review else "   "
            copy = " [Kopie]" if analysis.copy_number > 1 else ""
            self.log.insert(
                tk.END,
                f"{marker}Seite {analysis.page_number:>3}: {analysis.output_name}"
                f"{SOURCE_LABELS.get(analysis.source, '')}{copy}  ({analysis.confidence:.0%})\n",
            )
        summary = f"Fertig: {len(analyses)} Seiten, {len(review)} zur Prüfung markiert"
        self.status_text.set(summary)
        messagebox.showinfo("Fertig", f"{summary}.\nExport nach {output_dir}")


def main() -> None:
    root = tk.Tk()
    PdfNotesApp(root)
    root.mainloop()
