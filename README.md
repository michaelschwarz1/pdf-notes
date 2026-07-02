# PDF Notes

Eine Desktop-App, die einzelne Seiten aus einem PDF mit Musiknoten analysiert und nach einem einfachen Schema benennen kann.

## Aktueller Stand

- Basisprojekt für die Desktop-App angelegt
- Regelbasierte Erkennung für Titel, Instrument und Stimme
- einfacher Tkinter-Startpunkt für lokale Nutzung
- erste Tests für die Kernlogik

## Starten

```bash
python -m pdf_notes
```

## Tests

```bash
python -m unittest discover -s tests -v
```

## OCR-Hinweis

Die App unterstützt Text-Extraktion aus Bild-PDFs. Wenn die PDF keinen eingebetteten Text enthält, verwendet sie OCR.

Empfohlen:
- Installiere `paddleocr` für vollständige OCR-Unterstützung ohne Tesseract
- Alternativ installiere die Tesseract-Binärdatei und setze sie in den PATH

## Nächste Schritte

1. OCR-Integration für echte Text-Erkennung aus Musiknoten
2. bessere Layout-Heuristiken für Kopfzeilen und Randtexte
3. Review-UI für Korrekturen
4. Export in einzelne Dateien mit konsistentem Dateinamen
