"""Zwischenspeicher für OCR-Ergebnisse.

Gespeichert werden die erkannten Wörter je Seitenbereich, nicht die Auswertung. Verbesserungen
am Parser wirken dadurch auch auf bereits gelesene Dateien, ohne die langsame OCR zu wiederholen.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Dict, List, Sequence

from .ocr import OcrWord

CACHE_VERSION = 2  # 2: Koordinaten in Punkt statt Pixel

# region ("header" | "full") -> Seitenindex (als Text) -> Wörter
CacheData = Dict[str, Dict[str, List[list]]]


def file_key(paths: str | Path | Sequence[str | Path], settings: str) -> str:
    """Schlüssel aus Dateiinhalt(en) und OCR-Einstellungen: Umbenennen schadet nicht, Änderungen schon."""
    digest = hashlib.sha256()
    for path in [paths] if isinstance(paths, (str, Path)) else paths:
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        digest.update(b"|")
    digest.update(f"|v{CACHE_VERSION}|{settings}".encode())
    return digest.hexdigest()


class OcrCache:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def _path(self, key: str) -> Path:
        return self.directory / f"{key}.json"

    def load(self, key: str) -> CacheData:
        try:
            data = json.loads(self._path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def save(self, key: str, data: CacheData) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self._path(key).with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self._path(key))  # atomar: kein halb geschriebener Eintrag bei Absturz


def words_to_json(words: List[OcrWord]) -> List[list]:
    return [[w.text, w.x0, w.y0, w.x1, w.y1, round(w.conf)] for w in words]


def words_from_json(rows: List[list]) -> List[OcrWord]:
    return [OcrWord(*row) for row in rows]
