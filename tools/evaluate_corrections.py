"""Misst die Erkennung an den gespeicherten Korrekturen (Testfälle aus der Prüfansicht).

Aufruf:  python tools/evaluate_corrections.py [pfad/zu/corrections.json] [--ohne-gelernte]

Jede Korrektur in der App speichert die Kopfzeilen-Wörter der Seite und die richtige Antwort. Dieses
Skript lässt die aktuelle Erkennung erneut über alle Fälle laufen – so zeigt sich, ob eine Regeländerung
echte Fälle verbessert oder verschlechtert. Mit ``--ohne-gelernte`` werden die gelernten Schreibweisen
nicht geladen (misst die Regeln allein).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pdf_notes.cache import words_from_json  # noqa: E402
from pdf_notes.layout import analyze_words  # noqa: E402
from pdf_notes.memory import CorrectionMemory  # noqa: E402
from pdf_notes.settings import config_dir  # noqa: E402


def describe(label: dict | None) -> str:
    if not label:
        return "–"
    parts = [label["instrument"], f"in {label['tuning']}" if label.get("tuning") else "",
             f"{label['voice']}." if label.get("voice") else ""]
    return " ".join(p for p in parts if p)


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    path = Path(args[0]) if args else config_dir() / "corrections.json"
    memory = CorrectionMemory(path)
    if "--ohne-gelernte" not in sys.argv:
        memory.register_aliases()
    cases = [c for c in memory.cases if c["expected"]["kind"] == "start" and c["expected"]["label"]]
    if not cases:
        print(f"Keine Testfälle in {path}.")
        return 0
    correct = 0
    for case in cases:
        label = analyze_words(words_from_json(case["header"])).label
        expected = case["expected"]["label"]
        found = None if label is None else {"instrument": label.instrument, "tuning": label.tuning,
                                            "voice": label.voice}
        # In der Korrektur leer gelassene Felder (z. B. keine Stimmnummer eingetragen) zählen als "egal".
        ok = found is not None and found["instrument"] == expected["instrument"] and all(
            found[k] == expected[k] for k in ("tuning", "voice") if expected.get(k))
        correct += ok
        if not ok:
            print(f"  ✗ {case['name']} Seite {case['page']}: erwartet {describe(expected)}, erkannt {describe(found)}")
    print(f"{correct} von {len(cases)} Korrekturen erkennt die Erkennung jetzt selbst "
          f"({correct / len(cases):.0%}); {len(memory.aliases)} gelernte Schreibweisen.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
