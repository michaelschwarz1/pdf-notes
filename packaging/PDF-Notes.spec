# PyInstaller-Spezifikation für PDF-Notes.exe. Aufruf über build_exe.py, nicht direkt.
# -*- mode: python ; coding: utf-8 -*-
import os

ROOT = os.path.dirname(SPECPATH)  # noqa: F821 - von PyInstaller bereitgestellt
VENDOR = os.path.join(SPECPATH, "_vendor")  # noqa: F821

# Teile von Abhängigkeiten, die die App nie nutzt (spart rund die Hälfte der Größe):
EXCLUDED_MODULES = [
    "pymupdf.layout",  # optionale KI-Layoutanalyse samt ONNX-Modellen; PyMuPDF prüft per find_spec
    "PIL._avif", "PIL.AvifImagePlugin",  # Pillow lädt Bildformat-Plugins nur bei Bedarf
    "ssl", "_ssl",  # keine Netzwerkzugriffe in der App
    "numpy",
]
EXCLUDED_PATH_PARTS = [
    os.path.join("pymupdf", "layout"),
    os.path.join("pymupdf", "mupdf-devel"),  # Header und .lib-Dateien zum Kompilieren
]


def keep(entry):
    return not any(part in entry[0] for part in EXCLUDED_PATH_PARTS)


def tkdnd_datas():
    """Drag & Drop: tkinterdnd2 bringt keinen PyInstaller-Hook mit, die tkdnd-Bibliothek muss mit."""
    from importlib.metadata import distribution

    import tkinterdnd2

    package = os.path.dirname(tkinterdnd2.__file__)
    entries = [(os.path.join(package, "tkdnd", "win-x64"), os.path.join("tkinterdnd2", "tkdnd", "win-x64"))]
    for file in distribution("tkinterdnd2").files or []:
        if file.name.upper().startswith("LICENSE"):
            entries.append((str(file.locate()), "tkinterdnd2"))
    return entries


a = Analysis(  # noqa: F821
    [os.path.join(SPECPATH, "launcher.py")],  # noqa: F821
    pathex=[ROOT],
    datas=[
        (os.path.join(VENDOR, "tesseract"), "tesseract"),
        (os.path.join(VENDOR, "tessdata"), "tessdata"),
        (os.path.join(ROOT, "pdf_notes", "assets"), os.path.join("pdf_notes", "assets")),  # Schriften, Logo
        (os.path.join(ROOT, "LICENSE"), "."),  # AGPL-Text, angezeigt unter „Über“ → „Lizenz“
        *tkdnd_datas(),
        *([(os.path.join(VENDOR, "THIRD-PARTY-LICENSES.txt"), ".")]  # vom Build erzeugt (pip-licenses)
          if os.path.exists(os.path.join(VENDOR, "THIRD-PARTY-LICENSES.txt")) else []),
    ],
    hiddenimports=["tkinterdnd2"],
    excludes=EXCLUDED_MODULES,
)
a.datas = [entry for entry in a.datas if keep(entry)]
a.binaries = [entry for entry in a.binaries if keep(entry)]

pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="PDF-Notes",
    console=False,
    icon=os.path.join(ROOT, "pdf_notes", "assets", "brand", "signet.ico"),
    upx=False,
)
