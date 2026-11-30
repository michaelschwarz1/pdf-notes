"""Baut ``dist/PDF-Notes.exe``: eine einzelne Datei inkl. Python, Tesseract und Sprachmodellen.

Aufruf (Windows):  python build_exe.py

Voraussetzung nur auf dem Build-Rechner: Python 3.10+ und eine Tesseract-Installation
(C:\\Program Files\\Tesseract-OCR). Die Nutzer der .exe brauchen nichts davon.
Das Skript legt eine eigene Build-Umgebung (.venv-build) an, damit keine fremden
Pakete aus der normalen Python-Installation in die .exe geraten.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV = ROOT / ".venv-build"
VENV_PYTHON = VENV / "Scripts" / "python.exe"
VENDOR = ROOT / "packaging" / "_vendor"
DIST = ROOT / "dist"
EXE_NAME = "PDF-Notes"
LANGUAGES = ("deu", "eng")


def ensure_build_venv() -> None:
    """Startet das Skript in der Build-Umgebung neu, falls es noch nicht dort läuft."""
    if Path(sys.prefix).resolve() == VENV.resolve():
        return
    if not VENV_PYTHON.exists():
        print("Lege Build-Umgebung an ...")
        venv.create(VENV, with_pip=True)
    subprocess.check_call([str(VENV_PYTHON), "-m", "pip", "install", "-q", "--upgrade", "pip"])
    subprocess.check_call(
        [str(VENV_PYTHON), "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements.txt"), "pyinstaller"]
    )
    sys.exit(subprocess.call([str(VENV_PYTHON), str(Path(__file__).resolve()), *sys.argv[1:]]))


def find_tesseract() -> Path:
    from pdf_notes.ocr import _find_tesseract_binary

    binary = _find_tesseract_binary()
    if not binary:
        sys.exit("Tesseract nicht gefunden. Bitte installieren: https://github.com/UB-Mannheim/tesseract/wiki")
    return Path(binary)


def dll_closure(exe: Path) -> list[Path]:
    """Alle DLLs aus dem Tesseract-Ordner, die tesseract.exe direkt oder indirekt lädt.

    Der Ordner enthält auch Trainingswerkzeuge mit eigenen Abhängigkeiten (Pango, Cairo, ...),
    die für die Texterkennung nicht gebraucht werden.
    """
    import pefile

    available = {p.name.lower(): p for p in exe.parent.glob("*.dll")}
    needed: dict[str, Path] = {}
    todo = [exe]
    while todo:
        pe = pefile.PE(str(todo.pop()), fast_load=True)
        pe.parse_data_directories(
            directories=[
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"],
                pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_DELAY_IMPORT"],
            ]
        )
        entries = getattr(pe, "DIRECTORY_ENTRY_IMPORT", []) + getattr(pe, "DIRECTORY_ENTRY_DELAY_IMPORT", [])
        for entry in entries:
            name = entry.dll.decode().lower()
            if name in available and name not in needed:
                needed[name] = available[name]
                todo.append(available[name])
        pe.close()
    return sorted(needed.values())


def prepare_vendor(tesseract: Path) -> None:
    shutil.rmtree(VENDOR, ignore_errors=True)
    target = VENDOR / "tesseract"
    target.mkdir(parents=True)
    dlls = dll_closure(tesseract)
    for path in [tesseract, *dlls]:
        shutil.copy2(path, target)
    for name in ("LICENSE", "AUTHORS"):
        if (tesseract.parent / name).exists():
            shutil.copy2(tesseract.parent / name, target / f"TESSERACT-{name}.txt")
    size = sum(p.stat().st_size for p in target.iterdir()) / 1e6
    print(f"Tesseract: {len(dlls)} DLLs, {size:.0f} MB")

    from pdf_notes import setup_ocr
    from pdf_notes.ocr import PROJECT_TESSDATA

    setup_ocr.main()  # lädt fehlende Sprachmodelle nach ./tessdata
    (VENDOR / "tessdata").mkdir()
    for lang in LANGUAGES:
        shutil.copy2(PROJECT_TESSDATA / f"{lang}.traineddata", VENDOR / "tessdata")


def check_vendor_isolated() -> None:
    """Startet das eingesammelte Tesseract ohne Zugriff auf die Installation (leerer PATH)."""
    env = {"SYSTEMROOT": os.environ["SYSTEMROOT"], "PATH": os.environ["SYSTEMROOT"] + r"\System32",
           "TESSDATA_PREFIX": str(VENDOR / "tessdata")}
    exe = VENDOR / "tesseract" / "tesseract.exe"
    result = subprocess.run([str(exe), "--list-langs"], capture_output=True, text=True, env=env, cwd=VENDOR)
    if result.returncode != 0 or "deu" not in result.stdout:
        sys.exit(f"Eingesammeltes Tesseract startet nicht:\n{result.stdout}\n{result.stderr}")
    print("Tesseract-Bündel startet eigenständig:", ", ".join(result.stdout.split()[-2:]))


def run_pyinstaller() -> Path:
    import PyInstaller.__main__

    # Einstellungen (einzelne Datei, ohne Konsole, ausgeschlossene Teile) stehen in der Spec-Datei.
    PyInstaller.__main__.run([
        str(ROOT / "packaging" / f"{EXE_NAME}.spec"),
        "--noconfirm",
        "--clean",
        "--distpath", str(DIST),
        "--workpath", str(ROOT / "build" / "pyinstaller"),
    ])
    return DIST / f"{EXE_NAME}.exe"


def selftest(exe: Path) -> None:
    sample = next((ROOT / "example-files").glob("*.pdf"), None)
    if sample is None:
        print("Kein Beispiel-PDF in example-files/, Selbsttest übersprungen.")
        return
    with tempfile.TemporaryDirectory() as tmp:
        log = Path(tmp) / "selftest.log"
        # Leerer PATH: Die .exe darf weder Python noch die Tesseract-Installation finden.
        env = {"SYSTEMROOT": os.environ["SYSTEMROOT"], "PATH": os.environ["SYSTEMROOT"] + r"\System32",
               "TEMP": tmp, "TMP": tmp}
        code = subprocess.call([str(exe), "--selftest", str(sample), str(Path(tmp) / "out"), str(log)],
                               env=env, timeout=600)
        report = log.read_text(encoding="utf-8") if log.exists() else "(kein Protokoll)"
        exported = len(list((Path(tmp) / "out").rglob("*.pdf")))
        print(f"Selbsttest mit {sample.name}: Exit {code}, {exported} PDFs exportiert\n{report}")
        if code != 0 or "OK" not in report:
            sys.exit("Selbsttest fehlgeschlagen.")


def main() -> None:
    ensure_build_venv()
    sys.path.insert(0, str(ROOT))
    tesseract = find_tesseract()
    prepare_vendor(tesseract)
    check_vendor_isolated()
    exe = run_pyinstaller()
    print(f"\nFertig: {exe} ({exe.stat().st_size / 1e6:.0f} MB)")
    selftest(exe)


if __name__ == "__main__":
    main()
