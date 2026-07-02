from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Sequence

from .ocr import ocr_page

COMMON_INSTRUMENT_WORDS = {
    "trompete",
    "horn",
    "klarinette",
    "flöte",
    "oboe",
    "fagott",
    "violine",
    "viola",
    "cello",
    "kontrabass",
    "piano",
    "saxophon",
    "saxofon",
    "tuba",
    "harfe",
    "lyra",
    "gitarre",
    "schlagzeug",
    "posaune",
    "klavier",
    "basson",
}

COMMON_NON_INSTRUMENT_WORDS = {
    "mein",
    "heimatland",
    "marsch",
    "seite",
    "stimme",
    "voice",
    "part",
    "titel",
    "title",
    "page",
    "score",
    "partitur",
    "komponist",
    "composed",
    "by",
}


@dataclass
class PageAnalysis:
    page_number: int
    title: str
    instrument: str
    voice: str
    output_name: str
    raw_text: str


class RuleBasedExtractor:
    def __init__(self, custom_instruments: Sequence[str] | None = None) -> None:
        self.custom_instruments = [
            self._normalize_token(token)
            for token in (custom_instruments or [])
            if self._normalize_token(token)
        ]

    def analyze_text(self, text: str, page_number: int = 1) -> PageAnalysis:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        title = self._extract_title(lines)
        instrument = self._extract_instrument(lines, title=title)
        voice = self._extract_voice(lines)
        output_name = build_output_name(title, instrument, voice)
        return PageAnalysis(
            page_number=page_number,
            title=title,
            instrument=instrument,
            voice=voice,
            output_name=output_name,
            raw_text=text,
        )

    def _extract_title(self, lines: List[str]) -> str:
        candidates = []
        for line in lines:
            if self._looks_like_metadata(line):
                continue
            if len(re.findall(r"\w+", line)) >= 2:
                candidates.append(self._clean_value(line))
        if candidates:
            return candidates[0]
        if lines:
            return self._clean_value(lines[0])
        return "Unbekanntes Werk"

    def _extract_instrument(self, lines: List[str], title: str | None = None) -> str:
        for line in lines:
            if self._should_ignore_for_instrument(line, title):
                continue
            if self._looks_like_instrument_line(line):
                return self._clean_value(line)
        return "Unbekannt"

    def _extract_voice(self, lines: List[str]) -> str:
        for line in lines:
            lowered = line.lower()
            if re.search(r"(\d+\.?\s*stimme|stimme\s*\d+|voice\s*\d+|part\s*\d+)", lowered):
                return self._clean_value(line)
            if re.search(r"\b(sopran|alt|tenor|bass)\b", lowered):
                return self._clean_value(line)
        return "Unbekannt"

    def _should_ignore_for_instrument(self, line: str, title: str | None) -> bool:
        if self._is_voice_line(line):
            return True
        if self._looks_like_page_label(line):
            return True
        if title and self._normalize_token(title) == self._normalize_token(line):
            return True
        return False

    def _looks_like_metadata(self, line: str) -> bool:
        if self._is_voice_line(line):
            return True
        if self._looks_like_page_label(line):
            return True
        if self._matches_custom_instrument(line):
            return True
        return self._matches_known_instrument_words(line)

    def _looks_like_instrument_line(self, line: str) -> bool:
        if self._matches_custom_instrument(line):
            return True
        if self._matches_known_instrument_words(line):
            return True
        tokens = re.findall(r"[a-zäöüß]+", line.lower())
        if not tokens:
            return False
        if len(tokens) > 3:
            return False
        if any(token in COMMON_NON_INSTRUMENT_WORDS for token in tokens):
            return False
        if len(tokens) == 1 and len(tokens[0]) >= 4:
            return True
        if len(tokens) == 2 and any(len(token) >= 4 for token in tokens):
            return True
        return False

    def _matches_custom_instrument(self, line: str) -> bool:
        normalized = self._normalize_token(line)
        if not normalized:
            return False
        for instrument in self.custom_instruments:
            if re.search(rf"\b{re.escape(instrument)}\b", normalized):
                return True
        return False

    def _matches_known_instrument_words(self, line: str) -> bool:
        lowered = line.lower()
        for instrument in COMMON_INSTRUMENT_WORDS:
            if re.search(rf"\b{re.escape(instrument)}\b", lowered):
                return True
        return False

    def _is_voice_line(self, line: str) -> bool:
        lowered = line.lower()
        return bool(re.search(r"(\d+\.?\s*stimme|stimme\s*\d+|voice\s*\d+|part\s*\d+|\b(sopran|alt|tenor|bass)\b)", lowered))

    def _looks_like_page_label(self, line: str) -> bool:
        lowered = line.lower()
        return bool(re.search(r"\b(seite|page|p\.?\s*\d+)\b", lowered))

    def _normalize_token(self, value: str) -> str:
        return re.sub(r"[^a-zäöüß0-9]+", " ", value.lower()).strip()

    def _clean_value(self, value: str) -> str:
        cleaned = re.sub(r"\s+", " ", value).strip(" -\t")
        return cleaned or "Unbekannt"


def build_output_name(title: str, instrument: str, voice: str) -> str:
    parts = [
        _sanitize_component(title, default="Unbekanntes Werk"),
        _sanitize_component(instrument, default="Unbekannt"),
        _sanitize_component(voice, default="Unbekannt"),
    ]
    return " - ".join(part for part in parts if part)


def _sanitize_component(value: str, default: str) -> str:
    cleaned = re.sub(r"[^\wÄÖÜäöüß\- .]+", "", value).strip()
    return cleaned or default


def export_page_as_pdf(document, page_number: int, output_path: str | Path) -> None:
    import fitz  # type: ignore

    new_document = fitz.open()
    new_document.insert_pdf(document, from_page=page_number - 1, to_page=page_number - 1)
    new_document.save(output_path)
    new_document.close()


def export_page_as_png(page, output_path: str | Path) -> None:
    import fitz  # type: ignore

    pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
    pixmap.save(output_path)


def extract_from_pdf(
    pdf_path: str | Path,
    page_limit: int | None = None,
    ocr_if_empty: bool = True,
    export_dir: str | Path | None = None,
    export_format: str = "pdf",
    custom_instruments: Sequence[str] | None = None,
) -> List[PageAnalysis]:
    try:
        import fitz  # type: ignore
    except ImportError as exc:  # pragma: no cover - depends on runtime environment
        raise RuntimeError("PyMuPDF is required to extract PDF text. Install it via requirements.txt.") from exc

    document = fitz.open(pdf_path)
    extractor = RuleBasedExtractor(custom_instruments=custom_instruments)
    analyses: List[PageAnalysis] = []
    export_root = Path(export_dir) if export_dir else None
    if export_root is not None:
        export_root.mkdir(parents=True, exist_ok=True)

    for index, page in enumerate(document, start=1):
        if page_limit is not None and index > page_limit:
            break
        text = page.get_text("text") or ""
        if ocr_if_empty and not text.strip():
            text = ocr_page(page)
        analysis = extractor.analyze_text(text, page_number=index)
        analyses.append(analysis)

        if export_root is not None:
            extension = "png" if str(export_format).lower() == "png" else "pdf"
            export_path = export_root / f"{analysis.output_name}.{extension}"
            if extension == "png":
                export_page_as_png(page, export_path)
            else:
                export_page_as_pdf(document, index, export_path)

    document.close()
    return analyses
