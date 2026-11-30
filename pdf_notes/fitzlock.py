"""Gemeinsame Sperre für alle PyMuPDF-Zugriffe.

PyMuPDF (fitz) ist nicht threadsicher: Analyse-Thread und Vorschau in „Prüfen“ dürfen es nicht gleichzeitig
benutzen. Jeder Zugriff (Dokument öffnen, Seite laden, Rendern, Textextraktion) läuft unter ``FITZ_LOCK``.
Gesperrt wird pro Seite bzw. pro Render-Aufruf, nicht pro Stück, damit die Vorschau nur kurz warten muss.
Die OCR (Tesseract-Prozesse auf fertigen Bildern) braucht die Sperre nicht. Die Sperre ist reentrant,
verschachtelte Aufrufe sind also unproblematisch.
"""

import threading

FITZ_LOCK = threading.RLock()
