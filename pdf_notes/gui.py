from __future__ import annotations

import tkinter as tk
from pathlib import Path
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox

from .core import extract_from_pdf


class PdfNotesApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("PDF Notes Extractor")
        self.root.geometry("700x460")

        self.pdf_path = tk.StringVar()
        self.output_dir = tk.StringVar(value=str(Path.cwd() / "exports"))
        self.ocr_if_empty = tk.BooleanVar(value=True)
        self.export_format = tk.StringVar(value="pdf")
        self.custom_instruments = tk.StringVar(value="")
        self.group_by_instrument = tk.BooleanVar(value=False)
        self.status_text = tk.StringVar(value="Bereit")

        self._build_ui()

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

        tk.Label(frame, text="Optionale Instrumente (kommagetrennt)", anchor="w").pack(fill="x")
        tk.Entry(frame, textvariable=self.custom_instruments).pack(fill="x", pady=(4, 10))

        tk.Button(frame, text="Start verarbeiten", command=self.process_pdf, width=24).pack(anchor="w", pady=(8, 12))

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
        output_dir.mkdir(parents=True, exist_ok=True)
        self.status_text.set("Verarbeite PDF...")
        self.log.delete("1.0", tk.END)

        custom_instruments = [value.strip() for value in self.custom_instruments.get().split(",") if value.strip()]

        try:
            analyses = extract_from_pdf(
                pdf_path,
                ocr_if_empty=self.ocr_if_empty.get(),
                export_dir=output_dir,
                export_format=self.export_format.get(),
                custom_instruments=custom_instruments,
                group_by_instrument=self.group_by_instrument.get(),
            )
        except Exception as exc:  # pragma: no cover - UI path
            messagebox.showerror("Fehler", str(exc))
            self.status_text.set("Fehler")
            return

        for analysis in analyses:
            self.log.insert(tk.END, f"Seite {analysis.page_number}: {analysis.output_name}\n")

        self.status_text.set(f"Fertig: {len(analyses)} Seiten exportiert")
        messagebox.showinfo("Fertig", f"{len(analyses)} Seiten wurden als {self.export_format.get().upper()} nach {output_dir} exportiert.")


def main() -> None:
    root = tk.Tk()
    PdfNotesApp(root)
    root.mainloop()
