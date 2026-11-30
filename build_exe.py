"""Baut ``dist/PDF-Notes.exe``: eine einzelne Datei inkl. Python, Tesseract und Sprachmodellen.

Aufruf (Windows):  python build_exe.py

Neben der .exe entstehen in ``dist/`` (für die AGPL: wer die .exe weitergibt, gibt den Quellcode mit):

- ``pdf-notes-<version>-quellcode.zip``: der Quellcode genau des gebauten Commits (``git archive``)
- ``THIRD-PARTY-LICENSES.txt``: Lizenztexte aller Python-Pakete in der .exe und von Tesseract;
  liegt auch in der .exe und erscheint dort unter „Über“ → „Lizenz anzeigen …“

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
        [str(VENV_PYTHON), "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements.txt"), "pyinstaller",
         "pip-licenses"]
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


# Nur zum Bauen gebraucht, nicht in der .exe. PyInstaller selbst bleibt in der Liste: sein Startprogramm
# (Bootloader, GPL-2.0 mit Ausnahme) steckt in der .exe.
LICENSE_TOOLS = ("pip-licenses", "prettytable", "wcwidth", "tomli", "pip", "setuptools", "wheel",
                 "pefile", "altgraph", "pywin32-ctypes", "pyinstaller-hooks-contrib")


def write_third_party_licenses() -> Path:
    """Lizenztexte aller Pakete der Build-Umgebung (ohne reine Build-Werkzeuge) und von Tesseract."""
    target = VENDOR / "THIRD-PARTY-LICENSES.txt"
    result = subprocess.run(
        [str(VENV_PYTHON), "-m", "piplicenses", "--from=mixed", "--with-urls", "--with-license-file",
         "--no-license-path", "--format=plain-vertical", "--ignore-packages", *LICENSE_TOOLS],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},  # Windows gibt sonst cp1252 aus
    )
    parts = [result.stdout.strip()]
    tesseract_license = VENDOR / "tesseract" / "TESSERACT-LICENSE.txt"
    if tesseract_license.exists():
        parts.append("tesseract\nApache-2.0\nhttps://github.com/tesseract-ocr/tesseract\n"
                     + tesseract_license.read_text(encoding="utf-8", errors="replace"))
    parts.append("tessdata_best (deu, eng)\nApache-2.0\nhttps://github.com/tesseract-ocr/tessdata_best")
    target.write_text("\n\n".join(parts) + "\n", encoding="utf-8")
    shutil.copy2(target, DIST / target.name)
    print(f"Fremdlizenzen: {target.stat().st_size / 1e3:.0f} kB")
    return target


def source_archive(version: str) -> Path:
    """Quellcode des aktuellen Commits als ZIP (AGPL: gehört zu jeder weitergegebenen .exe)."""
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT,
                           capture_output=True, text=True, check=True).stdout.strip()
    if dirty:
        print("Warnung: Es gibt nicht committete Änderungen; das Archiv enthält nur den letzten Commit.")
    target = DIST / f"pdf-notes-{version}-quellcode.zip"
    subprocess.check_call(["git", "archive", "--format=zip", f"--prefix=pdf-notes-{version}/",
                           "-o", str(target), "HEAD"], cwd=ROOT)
    print(f"Quellcode: {target.name} ({target.stat().st_size / 1e3:.0f} kB)")
    return target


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


def make_sample_pdf(path: Path) -> Path:
    """Kleine Stimme mit eingebettetem Text, falls kein Beispiel in example-files/ liegt (z. B. im CI)."""
    import fitz

    with fitz.open() as document:
        for number in (1, 2):
            page = document.new_page(width=595, height=842)
            page.insert_text((60, 60), "Testmarsch", fontsize=18)
            page.insert_text((60, 90), "1. Trompete in B", fontsize=12)
            page.insert_text((450, 90), "Komponist", fontsize=10)
            page.insert_text((280, 800), str(number), fontsize=10)
        document.save(path)
    return path


def selftest(exe: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        sample = next((ROOT / "example-files").glob("*.pdf"), None) or make_sample_pdf(Path(tmp) / "Testmarsch.pdf")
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
    from pdf_notes.version import __version__

    tesseract = find_tesseract()
    prepare_vendor(tesseract)
    check_vendor_isolated()
    DIST.mkdir(exist_ok=True)
    write_third_party_licenses()
    exe = run_pyinstaller()
    print(f"\nFertig: {exe} ({exe.stat().st_size / 1e6:.0f} MB), Version {__version__}")
    selftest(exe)
    source_archive(__version__)


if __name__ == "__main__":
    main()
