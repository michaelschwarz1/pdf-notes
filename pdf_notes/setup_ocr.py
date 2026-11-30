"""Lädt die Tesseract-Sprachmodelle in den projektlokalen Ordner ``tessdata/``.

Aufruf: python -m pdf_notes.setup_ocr
Admin-Rechte sind nicht nötig; die App bevorzugt diesen Ordner automatisch.
"""

from __future__ import annotations

import urllib.request

from .ocr import PROJECT_TESSDATA

BASE_URL = "https://github.com/tesseract-ocr/tessdata_best/raw/main/"
MODELS = ("deu", "eng")


def main() -> None:
    PROJECT_TESSDATA.mkdir(exist_ok=True)
    for name in MODELS:
        target = PROJECT_TESSDATA / f"{name}.traineddata"
        if target.exists():
            print(f"{target.name} vorhanden")
            continue
        print(f"Lade {target.name} ...")
        urllib.request.urlretrieve(BASE_URL + target.name, target)
    print(f"Fertig: {PROJECT_TESSDATA}")


if __name__ == "__main__":
    main()
