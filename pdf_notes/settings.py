"""Einstellungen und Ablageorte der App (bleiben über Neustarts erhalten)."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Dict, List, Optional

APP_NAME = "PDF-Notes"


def config_dir() -> Path:
    """Einstellungen: %APPDATA%\\PDF-Notes (Windows), sonst ~/.config/pdf-notes."""
    base = os.environ.get("APPDATA")
    return Path(base) / APP_NAME if base else Path.home() / ".config" / "pdf-notes"


def cache_dir() -> Path:
    """Zwischenspeicher: %LOCALAPPDATA%\\PDF-Notes\\cache (Windows), sonst ~/.cache/pdf-notes."""
    base = os.environ.get("LOCALAPPDATA")
    return (Path(base) / APP_NAME if base else Path.home() / ".cache" / "pdf-notes") / "cache"


@dataclass
class Settings:
    output_dir: str = ""
    export_format: str = "pdf"
    group_by_title: bool = True
    group_by_instrument: bool = False
    skip_copies: bool = False
    recursive: bool = False
    ocr_if_empty: bool = True
    use_cache: bool = True
    correct_photos: bool = True
    custom_instruments: str = ""
    last_input_dir: str = ""
    # Export (Phase 3)
    export_parts: bool = True  # Einzelstimmen
    naming_template: str = "{Titel} - {Instrument} - {Stimme}"
    naming_language: str = "de"
    tuning_style: str = "de"
    metadata: bool = True
    optimize: bool = False
    write_reports: bool = True
    books: bool = False
    program_name: str = ""
    musician_folders: bool = False
    musician_books: bool = True
    band: List[dict] = field(default_factory=list)  # Besetzung: je Zeile Name, Instrument, Stimmung, Stimme …
    # Erkennung (Phase 4)
    full_pages: bool = False  # ganze Seiten lesen: findet auch Stimmen untereinander
    split_spreads: bool = True  # Doppelseiten (zwei Seiten auf einem Querformat-Blatt) einzeln behandeln
    renames: Dict[str, str] = field(default_factory=dict)  # Instrumente umbenennen, z. B. Kornett -> Flügelhorn
    # Darstellung: "system" (wie Windows) | "light" | "dark"
    theme: str = "system"


def settings_path() -> Path:
    return config_dir() / "settings.json"


def load_settings(path: Optional[Path] = None) -> Settings:
    path = path or settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    if not isinstance(data, dict):
        return Settings()
    known = {f.name for f in fields(Settings)}
    defaults = Settings()
    values = {}
    for name, value in data.items():
        # Unbekannte oder falsch typisierte Einträge (ältere Versionen, Handbearbeitung) ignorieren.
        if name in known and isinstance(value, type(getattr(defaults, name))):
            values[name] = value
    return Settings(**values)


def save_settings(settings: Settings, path: Optional[Path] = None) -> None:
    path = path or settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(settings), indent=2, ensure_ascii=False), encoding="utf-8")
