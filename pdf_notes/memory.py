"""Aus Korrekturen lernen.

Gespeichert in ``%APPDATA%\\PDF-Notes\\corrections.json``:
- pro Stück (erkannt am Dateiinhalt) die manuellen Entscheidungen und den geänderten Titel; beim
  nächsten Öffnen desselben Stücks sind sie sofort wieder da (von Hand gedrehte Seiten werden neu gelesen),
- gelernte Schreibweisen: wiederkehrende OCR-Fehler ("BASS CLARINK") werden zu Aliasen der Erkennung,
- Testfälle (Kopfzeilen-Wörter + richtige Antwort) für ``tools/evaluate_corrections.py``.
"""

from __future__ import annotations

import copy
import json
import re
from difflib import SequenceMatcher
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional

from . import instruments
from .cache import words_to_json
from .instruments import PartLabel, fold, parse_part_label, renamed

if TYPE_CHECKING:  # pragma: no cover
    from .core import DocumentResult, PageDecision, PageScan

MEMORY_VERSION = 1
MAX_CASES = 2000
MIN_ALIAS_SIMILARITY = 0.6  # gelernte Schreibweise muss dem Instrumentnamen deutlich ähneln
_WORD = re.compile(r"[A-Za-zÄÖÜäöüß]+")


def label_to_dict(label: Optional[PartLabel]) -> Optional[dict]:
    if label is None:
        return None
    return {"instrument": label.instrument, "voice": label.voice, "tuning": label.tuning, "clef": label.clef,
            "solo": label.solo}


def label_from_dict(data: Optional[dict]) -> Optional[PartLabel]:
    if not data:
        return None
    return PartLabel(renamed(data["instrument"]), data.get("voice", ""), data.get("tuning", ""), 1.0, "gelernt",
                     data.get("clef", ""), bool(data.get("solo", False)))


def decision_to_dict(decision: "PageDecision") -> dict:
    return {"kind": decision.kind, "label": label_to_dict(decision.label)}


class CorrectionMemory:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path
        self.data: dict = {"version": MEMORY_VERSION, "pieces": {}, "aliases": {}, "cases": []}
        if path is not None:
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and loaded.get("version") == MEMORY_VERSION:
                    self.data.update(loaded)
            except (OSError, ValueError):
                pass

    def save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:  # pragma: no cover - z. B. schreibgeschütztes Profil
            pass

    def snapshot(self) -> "CorrectionMemory":
        """Unveränderliche Kopie für den Analyse-Thread."""
        clone = CorrectionMemory(None)
        clone.data = copy.deepcopy(self.data)
        return clone

    # --- Stücke ---------------------------------------------------------------

    def _piece(self, result: "DocumentResult", create: bool = True) -> Optional[dict]:
        if not result.content_key:
            return None
        pieces = self.data["pieces"]
        if create:
            return pieces.setdefault(result.content_key, {"name": result.name, "title": None, "pages": {}})
        return pieces.get(result.content_key)

    def remember_decision(self, result: "DocumentResult", index: int, decision: "PageDecision") -> Optional[str]:
        """Manuelle Entscheidung merken; liefert eine neu gelernte Schreibweise (oder None)."""
        piece = self._piece(result)
        if piece is None:
            return None
        scan = result.scans[index]
        piece["pages"][scan.page_label] = decision_to_dict(decision)
        self._add_case(result, scan, decision)
        learned = self.learn_alias(scan, decision.label) if decision.label is not None else None
        self.save()
        return learned

    def forget_decision(self, result: "DocumentResult", index: int) -> None:
        piece = self._piece(result, create=False)
        if piece is not None and piece["pages"].pop(result.scans[index].page_label, None) is not None:
            self.save()

    def remember_title(self, result: "DocumentResult", title: str) -> None:
        piece = self._piece(result)
        if piece is not None:
            piece["title"] = title
            self.save()

    def remember_rotation(self, result: "DocumentResult", page_index: int, angle: int) -> None:
        """Von Hand gewählte Drehung einer Seite merken (Grad im Uhrzeigersinn, 0 = wie eingescannt)."""
        piece = self._piece(result)
        if piece is not None:
            piece.setdefault("rotations", {})[str(page_index)] = angle % 360
            self.save()

    def rotations(self, result: "DocumentResult") -> Dict[int, int]:
        piece = self._piece(result, create=False) or {}
        return {int(k): int(v) for k, v in piece.get("rotations", {}).items()}

    def apply(self, result: "DocumentResult") -> int:
        """Gespeicherte Korrekturen auf ein frisch analysiertes Stück anwenden; liefert ihre Anzahl.

        Gemerkte Drehungen lesen die betroffenen Seiten neu (OCR) und kommen deshalb zuerst.
        """
        from .core import PageDecision, apply_rotations, classify_pages

        piece = self._piece(result, create=False)
        if not piece:
            return 0
        applied = apply_rotations(result, self.rotations(result))
        if piece.get("title"):
            result.title = piece["title"]
            result.decisions = classify_pages(result.scans, result.title)  # Titel beeinflusst Folgeseiten
            applied += 1
        positions = {scan.page_label: i for i, scan in enumerate(result.scans)}
        for page_label, stored in piece["pages"].items():
            index = positions.get(page_label)
            if index is None:
                continue
            label = label_from_dict(stored.get("label"))
            decision = PageDecision.manual_start(label) if stored["kind"] == "start" else \
                PageDecision.manual_kind(stored["kind"])
            result.decisions[index] = decision
            applied += 1
        return applied

    # --- Schreibweisen --------------------------------------------------------

    def register_aliases(self) -> None:
        for alias, canonical in self.data["aliases"].items():
            instruments.add_alias(alias, canonical)

    def learn_alias(self, scan: "PageScan", label: PartLabel) -> Optional[str]:
        """Sucht in der Kopfzeile die Schreibweise, die die OCR für dieses Instrument gelesen hat.

        Gelernt wird nur, wenn die Erkennung die Phrase bisher nicht diesem Instrument zuordnet und sie
        einem bekannten Namen des Instruments deutlich ähnelt – so kommt kein Notenrauschen hinein.
        """
        targets = [alias for alias, canonical in instruments.ALIASES if canonical == label.instrument]
        if not targets:
            return None
        known = {alias for alias, _ in instruments.ALIASES}
        best: Optional[tuple] = None
        for phrase in scan.header.phrases:
            if phrase.conf < 40 or phrase.letters < 4:
                continue
            current = parse_part_label(phrase.text)
            if current is not None and current.instrument == label.instrument:
                return None  # die Erkennung kennt die Schreibweise schon
            tokens = _WORD.findall(phrase.text)
            for start in range(len(tokens)):
                for size in (1, 2, 3):
                    window = fold("".join(tokens[start:start + size]))
                    if len(tokens[start:start + size]) < size or len(window) < 4 or window in known:
                        continue
                    score = max(SequenceMatcher(None, window, target).ratio() for target in targets)
                    if score >= MIN_ALIAS_SIMILARITY and (best is None or score > best[0]):
                        best = (score, window)
        if best is None:
            return None
        self.data["aliases"][best[1]] = label.instrument
        instruments.add_alias(best[1], label.instrument)
        return best[1]

    # --- Testfälle ------------------------------------------------------------

    def _add_case(self, result: "DocumentResult", scan: "PageScan", decision: "PageDecision") -> None:
        words = [w for phrase in scan.header.phrases for w in phrase.words]
        cases: List[dict] = self.data["cases"]
        key = (result.content_key, scan.page_label)
        cases[:] = [c for c in cases if (c.get("piece"), c.get("page")) != key]  # neueste Korrektur gilt
        cases.append({"piece": result.content_key, "name": result.name, "page": scan.page_label,
                      "header": words_to_json(words), "expected": decision_to_dict(decision)})
        del cases[:-MAX_CASES]

    @property
    def cases(self) -> List[dict]:
        return self.data["cases"]

    @property
    def aliases(self) -> Dict[str, str]:
        return self.data["aliases"]
