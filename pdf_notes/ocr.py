from __future__ import annotations

import os
import re
import shutil
from typing import Optional

import fitz
import numpy as np
from PIL import Image

try:
    import pytesseract
    from pytesseract import TesseractNotFoundError
except ImportError:  # pragma: no cover
    pytesseract = None
    TesseractNotFoundError = RuntimeError

try:
    from paddleocr import PaddleOCR
except ImportError:  # pragma: no cover
    PaddleOCR = None

_PADDLE_OCR_ENGINE: Optional["PaddleOCR"] = None


def render_page_image(page: fitz.Page, dpi: int = 220) -> Image.Image:
    matrix = fitz.Matrix(dpi / 72.0, dpi / 72.0)
    pix = page.get_pixmap(matrix=matrix, alpha=False)
    mode = "RGB" if pix.n < 4 else "RGBA"
    return Image.frombytes(mode, [pix.width, pix.height], pix.samples)


def _find_tesseract_binary() -> Optional[str]:
    if pytesseract is None:
        return None
    candidate = pytesseract.pytesseract.tesseract_cmd
    if candidate and os.path.exists(candidate):
        return candidate
    if shutil.which("tesseract"):
        return shutil.which("tesseract")
    common_paths = [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    for path in common_paths:
        if os.path.exists(path):
            return path
    return None


def ocr_image(image: Image.Image, languages: str = "deu+eng") -> str:
    tesseract_path = _find_tesseract_binary()
    if pytesseract is not None and tesseract_path is not None:
        pytesseract.pytesseract.tesseract_cmd = tesseract_path
        try:
            return pytesseract.image_to_string(image, lang=languages).strip()
        except Exception:
            pass

    if PaddleOCR is not None:
        return _paddle_ocr_text(image)

    raise RuntimeError(
        "Keine OCR-Engine gefunden. Installiere Tesseract oder paddleocr."
    )


def _paddle_ocr_text(image: Image.Image) -> str:
    global _PADDLE_OCR_ENGINE
    if _PADDLE_OCR_ENGINE is None:
        _PADDLE_OCR_ENGINE = PaddleOCR(use_angle_cls=True, lang="de")

    image_array = np.asarray(image.convert("RGB"))
    result = _PADDLE_OCR_ENGINE.ocr(image_array)
    lines: list[str] = []
    for block in result:
        if len(block) < 2:
            continue
        for item in block[1]:
            if len(item) < 2:
                continue
            text = str(item[1][0]).strip()
            if text:
                lines.append(text)
    return "\n".join(lines).strip()


def ocr_page(page: fitz.Page, dpi: int = 220) -> str:
    image = render_page_image(page, dpi=dpi)
    return ocr_image(image)
