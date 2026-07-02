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

INSTRUMENT_VARIANTS = {
    "flugelhorn": "Flügelhorn",
    "fligelhorn": "Flügelhorn",
    "fluegelhorn": "Flügelhorn",
    "flügelhorn": "Flügelhorn",
    "fliigelhorn": "Flügelhorn",
    "fliigelhor": "Flügelhorn",
    "flügelhor": "Flügelhorn",
    "flote": "Flöte",
    "fleute": "Flöte",
    "flöte": "Flöte",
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

    def analyze_text(self, text: str, page_number: int = 1, default_title: str | None = None) -> PageAnalysis:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        title = self._extract_title(lines, default_title=default_title)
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

    def _extract_title(self, lines: List[str], default_title: str | None = None) -> str:
        candidates = []
        for line in lines:
            if self._looks_like_metadata(line):
                continue
            if len(re.findall(r"\w+", line)) >= 2:
                candidates.append(self._clean_value(line))
        if candidates:
            return candidates[0]
        if default_title:
            return self._clean_value(default_title)
        for line in lines:
            if not self._looks_like_metadata(line) and len(re.findall(r"\w+", line)) >= 1:
                return self._clean_value(line)
        if lines:
            return self._clean_value(lines[0])
        return "Unbekanntes Werk"

    def _extract_instrument(self, lines: List[str], title: str | None = None) -> str:
        for line in lines:
            if self._should_ignore_for_instrument(line, title):
                continue
            normalized_instrument = self._normalize_instrument_line(line)
            if normalized_instrument:
                return normalized_instrument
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
        if self._is_list_row(line):
            return True
        if title and self._normalize_token(title) == self._normalize_token(line):
            return True
        return False

    def _looks_like_metadata(self, line: str) -> bool:
        if self._is_voice_line(line):
            return True
        if self._looks_like_page_label(line):
            return True
        if self._is_list_row(line):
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

    def _normalize_instrument_line(self, line: str) -> str | None:
        normalized = self._normalize_token(line)
        if not normalized:
            return None

        if self._matches_custom_instrument(line):
            return self._clean_value(line)

        for variant, canonical in INSTRUMENT_VARIANTS.items():
            if re.search(rf"\b{re.escape(variant)}\b", normalized):
                number = self._extract_instrument_number(normalized, variant)
                if number:
                    return f"{canonical} {number}"
                return canonical

        if self._matches_known_instrument_words(line):
            base = self._strip_voice_qualifiers(line)
            number = self._extract_instrument_number(normalized, line)
            if number and not re.search(rf"\b{re.escape(number)}\b", base):
                base = f"{base} {number}"
            return self._clean_value(base)

        tokens = re.findall(r"[a-zäöüß]+", normalized)
        if len(tokens) <= 3 and not any(token in COMMON_NON_INSTRUMENT_WORDS for token in tokens):
            return self._clean_value(line)
        return None

    def _extract_instrument_number(self, normalized_line: str, variant: str) -> str | None:
        pattern_before = re.search(rf"\b(\d+)\.?\s*{re.escape(variant)}\b", normalized_line)
        if pattern_before:
            return pattern_before.group(1)
        pattern_after = re.search(rf"\b{re.escape(variant)}\s*(\d+)\b", normalized_line)
        if pattern_after:
            return pattern_after.group(1)
        generic_number = re.search(r"\b(\d+)\b", normalized_line)
        if generic_number:
            return generic_number.group(1)
        return None

    def _strip_voice_qualifiers(self, line: str) -> str:
        stripped = re.sub(r"\b(stimme|voice|part)\b.*$", "", line, flags=re.I).strip()
        return re.sub(r"[\-–:]$", "", stripped).strip()

    def _is_list_row(self, line: str) -> bool:
        lowered = line.lower()
        return bool(re.search(r"^\s*\d+\s*x\s*|\d+\s*x\s+.*in\s+\w+", lowered))

    def _matches_known_instrument_words(self, line: str) -> bool:
        lowered = line.lower()
        for instrument in COMMON_INSTRUMENT_WORDS:
            if re.search(rf"\b{re.escape(instrument)}\b", lowered):
                return True
        for variant in INSTRUMENT_VARIANTS:
            if re.search(rf"\b{re.escape(variant)}\b", lowered):
                return True
        return False

    def _is_voice_line(self, line: str) -> bool:
        lowered = line.lower()
        return bool(re.search(r"(\d+\.?\s*stimme|stimme\s*\d+|voice\s*\d+|part\s*\d+|\b(sopran|alt|tenor|bass)\b)", lowered))

    def _looks_like_page_label(self, line: str) -> bool:
        lowered = line.lower()
        return bool(re.search(r"\b(seite|page|p\.?\s*\d+)\b", lowered))

    def _normalize_token(self, value: str) -> str:
        normal = re.sub(r"[^a-zäöüß0-9]+", " ", value.lower()).strip()
        return self._apply_ocr_corrections(normal)

    def _apply_ocr_corrections(self, value: str) -> str:
        if not value:
            return value
        corrections = {
            "fliigelhorn": "flugelhorn",
            "fliigelhor": "flugelhorn",
            "flügelhor": "flugelhorn",
            "flügelhorm": "flugelhorn",
            "flügelhornn": "flugelhorn",
            "fluegelhor": "flugelhorn",
            "fluegelhornn": "flugelhorn",
            "flugelhorm": "flugelhorn",
            "flugelhornn": "flugelhorn",
        }
        for typo, fix in corrections.items():
            if typo in value:
                value = value.replace(typo, fix)
        return value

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
    group_by_instrument: bool = False,
) -> List[PageAnalysis]:
    try:
        import fitz  # type: ignore
    except ImportError as exc:  # pragma: no cover - depends on runtime environment
        raise RuntimeError("PyMuPDF is required to extract PDF text. Install it via requirements.txt.") from exc

    document = fitz.open(pdf_path)
    extractor = RuleBasedExtractor(custom_instruments=custom_instruments)
    default_title = Path(pdf_path).stem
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
        analysis = extractor.analyze_text(text, page_number=index, default_title=default_title)
        analyses.append(analysis)

        if export_root is not None:
            extension = "png" if str(export_format).lower() == "png" else "pdf"
            export_folder = export_root
            if group_by_instrument and analysis.instrument and analysis.instrument != "Unbekannt":
                instrument_folder = _sanitize_component(analysis.instrument, default=analysis.instrument)
                export_folder = export_root / instrument_folder
                export_folder.mkdir(parents=True, exist_ok=True)
            export_path = export_folder / f"{analysis.output_name}.{extension}"
            if extension == "png":
                export_page_as_png(page, export_path)
            else:
                export_page_as_pdf(document, index, export_path)

    document.close()
    return analyses
