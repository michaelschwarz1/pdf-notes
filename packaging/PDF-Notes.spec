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


a = Analysis(  # noqa: F821
    [os.path.join(SPECPATH, "launcher.py")],  # noqa: F821
    pathex=[ROOT],
    datas=[
        (os.path.join(VENDOR, "tesseract"), "tesseract"),
        (os.path.join(VENDOR, "tessdata"), "tessdata"),
    ],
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
    upx=False,
)
