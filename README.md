# PDF Notes

Eine Desktop-App, die eingescannte Notensätze in einzelne Stimmen zerlegt und jede Stimme nach dem Schema
`Titel - Instrument in Stimmung - n. Stimme` exportiert, z. B. `Mein Heimatland - Klarinette in B - 2. Stimme.pdf`.

## Einrichtung

```bash
pip install -r requirements.txt
python -m pdf_notes.setup_ocr      # lädt das deutsche Tesseract-Modell nach ./tessdata
```

Voraussetzung ist die Tesseract-Binärdatei (Windows: `C:\Program Files\Tesseract-OCR\`). Die Sprachmodelle
liegen projektlokal in `tessdata/`, dafür sind keine Admin-Rechte nötig. Ohne deutsches Modell zeigt die App
eine Warnung an, und Umlaute („Flöte", „Flügelhorn") werden deutlich schlechter erkannt.

## Starten

```bash
python -m pdf_notes
```

Die App hat vier Reiter:

**1. Dateien & Analyse**
- Dateien oder ganze Ordner hinzufügen (optional mit Unterordnern) – über die Buttons oder per Drag & Drop
  aus dem Explorer an eine beliebige Stelle im Fenster (`tkinterdnd2`). Die Liste lässt sich per Klick
  an- und abwählen („Alle"/„Keine", Leertaste für markierte Zeilen). Analysiert werden nur die
  angehakten Stücke. Ein Fehler in einer Datei bricht den Stapel nicht ab.
- **Eingabe:** PDFs oder Bilder (JPG, PNG, TIFF auch mehrseitig, BMP, WebP, HEIC vom iPhone).
  Bilder im selben Ordner ergeben ein Stück, sortiert nach Dateiname („Foto 2" vor „Foto 10");
  der Ordnername ist der Titel-Vorschlag. Fotos werden nach EXIF aufgerichtet und auf Druckauflösung
  verkleinert. Mit „Fotos entzerren" wird das Blatt im Foto gesucht, Perspektive und Schräglage
  werden korrigiert (bildfüllende Scans bleiben unverändert).
- **Gedrehte Seiten** (quer oder kopfüber eingescannt) werden erkannt und im Export aufgerichtet.
  Hoch/quer verraten die Notenlinien, kopfüber die Lesbarkeit der Kopfzeile.
- **Mehrere Stimmen auf einer Seite** (z. B. vier Marschbuch-Stimmen im 2×2-Raster) werden an den
  wiederholten Titeln bzw. Stimmbezeichnungen erkannt und als eigene Bereiche („Seite 3 oben links")
  zugeordnet und zugeschnitten exportiert. Es wird immer die ganze Seite aufgeteilt; ein unlesbares Feld
  erscheint mit ⚠ zur Zuordnung.
- **Doppelseiten** (zwei Hochformat-Seiten nebeneinander auf einem Querformat-Blatt, z. B. A3-Scans) werden
  am leeren Streifen in der Mitte erkannt und als „Seite 3 links“ / „Seite 3 rechts“ einzeln zugeordnet und
  exportiert; eine leere Hälfte entfällt. Die laufende Kopfzeile der rechten Seite („Titel / 1. Horn in F“)
  bestimmt dabei auch die Stimme der linken. Abschaltbar mit „Doppelseiten teilen“.
- Bereits gelesene Dateien kommen aus dem Zwischenspeicher und sind in rund einer Sekunde fertig
  (`%LOCALAPPDATA%\PDF-Notes\cache`; erkannt am Dateiinhalt, Umbenennen schadet nicht).

**2. Prüfen**
- Alle Seiten mit ihrer Zuordnung. Unsichere Seiten sind gelb mit ⚠ markiert; nach der Analyse ist die
  erste davon ausgewählt. „Nur zu prüfende Seiten" blendet den Rest aus.
- **Schon während der Analyse prüfen:** Bei mehreren Dateien oder Ordnern erscheint jedes fertige Stück sofort
  hier; „Prüfen" ist ab dem ersten Stück offen und das ⚠ in der Schrittleiste zählt live mit. Der Export
  bleibt gesperrt, bis alle Stücke analysiert sind; Seiten drehen geht erst danach.
- Vorschau der ausgewählten Seite (Kopfbereich oder ganze Seite) und der erkannte Text.
- Jede Seite lässt sich ändern: **neue Stimme** (Instrument, Stimmung, Stimme, Schlüssel, Solo),
  **Folgeseite** der vorherigen Stimme, **Besetzungsliste** oder **ignorieren**. Enter übernimmt und
  springt zur nächsten ⚠-Seite. „Automatik wiederherstellen" macht eine Änderung rückgängig.
  Auch der Titel des Stücks ist änderbar.
- **Seite drehen:** ↺/↻ über der Vorschau drehen eine ganze Seite um 90°, falls die automatische
  Drehungserkennung danebenlag. Die Seite wird neu gelesen und neu zugeordnet; die Drehung gilt auch im
  Export und wird für dasselbe Stück gemerkt.
- „Weiter zum Export →" führt zum nächsten Reiter.

**3. Export**
- **Ziel:** Einzelstimmen als PDF oder PNG, Ordner pro Stück und/oder Instrument, Kopien optional nur einmal:
  `Export-Ordner/Mein Heimatland/Klarinette/Mein Heimatland - Klarinette in B - 2. Stimme.pdf`
- **Dateinamen-Vorlage** mit Platzhaltern `{Titel} {Instrument} {Instrumentname} {Stimmung} {Stimme}
  {Schlüssel} {Komponist}`; leere Felder fallen samt Trennzeichen weg. Instrumentnamen und Stimmen auf
  Deutsch oder Englisch („Clarinet in Bb – 1st"), Stimmung als B/Es oder Bb/Eb. Ein Beispiel wird live angezeigt.
- **PDF-Metadaten:** Titel, Komponist und Stimme stehen in jeder PDF (Notenapps wie forScore oder
  MobileSheets können sie anzeigen).
- **Für Tablets optimieren:** reines Schwarzweiß mit ausgeglichener Beleuchtung (Schatten und vergilbtes
  Papier werden weiß) und knappem Rand. Die Dateien werden 3- bis 25-mal kleiner. Dauert pro Seite etwas länger.
- **Übersicht als CSV** (`Übersicht.csv`, öffnet direkt in Excel): jede Stimme mit Herkunft und Datei;
  `Vollständigkeit.csv`: Abgleich mit der Besetzungsliste im PDF („1 x Partitur – fehlt").
- **Programm:** Reihenfolge der Stücke festlegen (↑/↓), dann
  - **Mappe pro Stimme**: alle Stücke in einer PDF mit Lesezeichen pro Stück (Ordner `Mappen`). Eine Stimme
    „1.+2." kommt in beide Mappen, eine Stimme ohne Nummer in alle nummerierten.
  - **Ordner pro Musiker** laut Besetzung (Ordner `Musiker/<Name>`), optional mit persönlicher Mappe.
- **Prüfbericht** vor dem Export: offene ⚠-Seiten, Lücken laut Besetzungsliste und laut Besetzung
  („Bugler's Holiday: keine Stimme für Ben (Horn in F – 3. Stimme)").

**4. Besetzung**
- Eine Zeile pro Musiker und Stimme (Name, Instrument, Stimmung, Stimme, Schlüssel, Solo); wer mehrere Stimmen
  spielt, bekommt mehrere Zeilen. Gleichwertige Bezeichnungen werden berücksichtigt (Bass = Tuba,
  Bariton = Euphonium, Kornett = Flügelhorn): Wer Flügelhorn spielt, bekommt die Kornett-Stimme, wenn das Stück
  keine Flügelhorn-Stimme hat.

**Erweiterte Erkennung** (Reiter 1, optional): „Ganze Seiten lesen" findet auch zwei Stimmen
untereinander auf einer Seite (z. B. zwei halbseitige Stimmen). Die Analyse dauert dabei etwa doppelt so lange.
Ist die Teilung nur aus Stimmbezeichnungen erschlossen (kein wiederholter Titel), wird sie zur Prüfung markiert.

**Aus Korrekturen lernen:** Jede Korrektur im Reiter „Prüfen" wird gespeichert
(`%APPDATA%\PDF-Notes\corrections.json`).
- Öffnest du dasselbe Stück wieder (erkannt am Inhalt), sind Zuordnungen und geänderter Titel sofort da.
- Hat die OCR eine Bezeichnung falsch gelesen (z. B. „BASS CLARINK"), lernt die Erkennung diese Schreibweise
  und ordnet sie künftig selbst richtig zu. Gelernt wird nur, was dem Instrumentnamen deutlich ähnelt.
- Jede Korrektur ist zugleich ein Testfall: `python tools/evaluate_corrections.py` zeigt, wie viele deiner
  Korrekturen die Erkennung inzwischen selbst schafft (mit `--ohne-gelernte` ohne gelernte Schreibweisen).

**Instrumente umbenennen** (Einstellungen): z. B. „Kornett → Flügelhorn“ oder „Bass → Tuba“. Erkannte
Stimmen tragen dann euren Namen, in der Prüfansicht, in Dateinamen, Ordnern, Metadaten und bei der Besetzung
(Stimmung und Stimme bleiben: „Baß in Es“ wird „Tuba in Es“). Gilt ab der nächsten Analyse.

Einstellungen (Ordner, Optionen, eigene Instrumente) bleiben über Neustarts erhalten
(`%APPDATA%\PDF-Notes\settings.json`).

## Windows-Programm (.exe) bauen

```bash
python build_exe.py
```

Ergebnis: `dist/PDF-Notes.exe` (rund 65 MB). Die Datei enthält Python, alle Pakete, Tesseract und die
Sprachmodelle. Nutzer müssen nichts installieren. Der Exportordner liegt standardmäßig neben der `.exe`.

Das Skript legt eine eigene Build-Umgebung (`.venv-build`) an und übernimmt aus der Tesseract-Installation
nur die DLLs, die `tesseract.exe` tatsächlich lädt. Danach testet es die fertige `.exe` mit leerem `PATH`
an einem Beispiel-PDF aus `example-files/` (fehlt der Ordner, erzeugt es selbst eine kleine Test-Stimme).
Voraussetzung auf dem Build-Rechner: Python, Git und Tesseract.

Neben der `.exe` legt es in `dist/` ab:

- `pdf-notes-<version>-quellcode.zip`: der Quellcode genau des gebauten Commits (`git archive`)
- `THIRD-PARTY-LICENSES.txt`: Lizenztexte aller Pakete in der `.exe` und von Tesseract. Die Datei steckt
  auch in der `.exe` und erscheint dort unter „Über“ → „Lizenz anzeigen …“.

### Release veröffentlichen

Die Versionsnummer steht in [pdf_notes/version.py](pdf_notes/version.py). Für ein Release dort erhöhen,
committen und einen passenden Tag pushen:

```bash
git tag v1.0.0
git push origin v1.0.0
```

Der Workflow [release.yml](.github/workflows/release.yml) baut dann auf GitHub (Windows): Tests, `.exe` mit
Selbsttest, Quellcode-Archiv, Fremdlizenzen. Er legt ein GitHub-Release mit `PDF-Notes-<version>.exe`, dem
Quellcode, `LICENSE.txt`, `THIRD-PARTY-LICENSES.txt` und Prüfsummen an. Passt der Tag nicht zur Version in
`version.py`, bricht er ab. Unter Actions → „Release“ → „Run workflow“ lässt er sich auch ohne Tag starten;
dann entsteht kein Release, die Dateien liegen nur als Artefakt am Lauf.

Lizenzhinweis: siehe [Lizenz](#lizenz). Die `.exe` enthält außerdem Tesseract (Apache 2.0) und
`pillow-heif` für HEIC-Fotos; dessen Wheels bringen den Encoder x265 (GPL-2.0) mit.

## Wie die Erkennung funktioniert

1. **Nur der Kopfbereich** (obere 22 % der Seite) wird per OCR gelesen, inklusive der Position jedes Worts.
   Notenzeilen erzeugen so keinen Text-Müll. PDFs mit eingebettetem Text brauchen keine OCR.
2. **Wörter werden zu Phrasen gruppiert** (gleiche Höhe, kleiner Abstand). „Klarinette in Bb 1",
   „Abendrot" und „von Milo Srajber" bleiben dadurch getrennt, auch wenn sie auf einer Zeile stehen.
3. **Instrumentenkatalog mit unscharfem Abgleich** ([instruments.py](pdf_notes/instruments.py)):
   OCR-Fehler wie „Fliigelhorn" oder „T rompete" werden toleriert. Stimme (`1.`, `2`, `1. u. 2.`) und
   Stimmung (`in Bb`, `/ B`, `Bb-`, eigene Zeile) werden getrennt erkannt und vereinheitlicht (Bb → B, Eb → Es).
4. **Fallback auf die ganze Seite**, wenn im Kopf keine Stimme steht (Bezeichnung mittig/unten,
   Besetzungsliste).
5. **Seiten zu Stimmen zusammensetzen:** Der Stücktitel wird per Mehrheitsentscheid über alle Seiten
   bestimmt. Eine Seite ohne Stimme und ohne Titel gilt als Folgeseite der vorherigen Stimme und wird an
   deren PDF angehängt. Weitere Exemplare derselben Stimme werden nummeriert („(2)") oder auf Wunsch
   übersprungen.

Jede Seite bekommt einen Sicherheitswert. Seiten unter 85 % sind in der Ausgabe mit ⚠ markiert.

Eigene Instrumente lassen sich in der Oberfläche ergänzen oder dauerhaft in `CATALOG` eintragen.

## Als Dienst ohne Oberfläche (z. B. für Capellio)

```bash
python -m pdf_notes.dienst stueck.pdf      # Analyse als JSON auf der Standardausgabe
python -m pdf_notes.dienst --port 8000     # HTTP: POST /analyse (Body = PDF), GET /gesundheit
docker build -t pdf-notes-dienst . && docker run -p 8000:8000 pdf-notes-dienst
```

Ergebnis: Titel, Komponist und je Einheit (ganze Seite oder Bereich, z. B. „oben links“) die Art
(`stimme`, `folgeseite`, `besetzungsliste`, `ignoriert`, `unbekannt`), die erkannte Stimme (Text,
Instrument, Nummern, Stimmung, Schlüssel, Solo), Sicherheit, Prüfhinweis, Exemplar-Nummer bei Kopien,
Drehung (Grad, wird auf `/Rotate` addiert) und der Bereich in Anteilen der Seite (Ursprung oben links).
Exportiert wird nichts. `?ganzeSeiten=1` entspricht der Option „Ganze Seiten lesen“.

Das Docker-Image enthält Tesseract mit dem deutschen Modell aus `tessdata_best` wie die Windows-App
(mit dem kleinen Modell des Debian-Pakets wurden 4 von 64 Seiten schlechter gelesen) und setzt
`OMP_THREAD_LIMIT=1` (sonst bremsen sich die parallelen Tesseract-Prozesse aus: 6 Minuten statt
9 Sekunden). Der Dienst hat keine Anmeldung und ist nur für interne Netze gedacht.

## Tests

```bash
python -m unittest discover -s tests -v
```

`tests/fixtures/header_words.json` enthält die echten OCR-Ergebnisse der Kopfbereiche aus den beiden
Beispiel-PDFs (131 Seiten). Jede Regeländerung wird gegen diese Daten geprüft.

## Nächste Schritte

Siehe [ROADMAP.md](ROADMAP.md).

## Lizenz

Copyright (C) 2026 Michael Schwarz

pdf-notes ist freie Software unter der **GNU Affero General Public License, Version 3 oder später**
(AGPL-3.0-or-later), siehe [LICENSE](LICENSE). Grund ist PyMuPDF, das selbst unter der AGPL steht.

Was das praktisch heißt:

- Wer pdf-notes weitergibt (Quellcode oder `.exe`), gibt es unter derselben Lizenz und mit Quellcode weiter.
- Wer den Dienst (`python -m pdf_notes.dienst`, Docker-Image) über ein Netzwerk anbietet, nennt den Nutzern
  den Quellcode. Der Dienst liefert Lizenz und Adresse unter `GET /quelle`, in `GET /gesundheit` und in
  jeder Analyse (`lizenz`, `quelltext`). Wer eine geänderte Fassung betreibt, setzt `PDF_NOTES_QUELLTEXT`
  auf die Adresse des geänderten Quellcodes.
- Programme, die den Dienst nur über HTTP aufrufen (z. B. Capellio), sind davon nicht betroffen.
