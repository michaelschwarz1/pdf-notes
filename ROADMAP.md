# Roadmap

Stand: 30.11.2026. Aufwand grob geschätzt: **S** = bis 1 Tag, **M** = 2–4 Tage, **L** = 1–2 Wochen.

Die Phasen bauen aufeinander auf. Phase 1 ist die Grundlage für fast alles Weitere: Solange die App
direkt nach der Analyse exportiert, gibt es keinen Ort, an dem man prüfen, korrigieren oder auswählen kann.

## Phase 1 – Prüfen und korrigieren vor dem Export ✅

Umgesetzt am 30.11.2026 (siehe README, Reiter „Prüfen & Exportieren").

Ziel: Keine Seite landet mehr ungeprüft als „Unbekannt" im Export.

| Funktion | Nutzen | Aufwand |
|---|---|---|
| **Zwei Schritte: Analysieren → Prüfen → Exportieren** | Export erst nach Freigabe; Grundlage für alle Punkte dieser Phase | M |
| **PDF-Vorschau** | Seite (bzw. Kopfbereich) neben dem Erkennungsergebnis anzeigen, Zoom, Blättern | M |
| **Unbekannte Seiten zuordnen** | Instrument, Stimmung und Stimme per Auswahlliste setzen; „Folgeseite von …", „Seite ignorieren"; Filter „nur ⚠-Seiten" | M |
| **Seiten verschieben** | Seite einer anderen Stimme zuordnen, Folgeseiten lösen oder verbinden | S |
| **OCR-Ergebnisse zwischenspeichern** | Gleiche Datei erneut öffnen = sofort fertig (Schlüssel: Datei-Hash) | S |
| **Einstellungen merken** | Letzte Ordner, Optionen und eigene Instrumente bleiben über Neustarts erhalten | S |

## Phase 2 – Mehr Eingabeformate ✅

Umgesetzt am 30.11.2026.

| Funktion | Umsetzung |
|---|---|
| **Bilder als Eingabe** | JPG, PNG, TIFF (mehrseitig), BMP, WebP, HEIC; Bilder eines Ordners = ein Stück |
| **Drehung erkennen** | Eigene Erkennung über Notenlinien und Lesbarkeit der Kopfzeile (Tesseract-OSD ist bei Noten unzuverlässig) |
| **Fotos entzerren** | Blatt im Foto finden, Perspektive und Schräglage korrigieren; ohne OpenCV |
| **Mehrere Stimmen pro Seite teilen** | Raster aus wiederholten Titeln/Bezeichnungen (2×1, 1×2, 2×2 …), z. B. Marschbuch-Format |

Offen: Die Foto-Korrektur ist bisher nur mit nachgestellten Fotos getestet, nicht mit echten Handyfotos.

## Phase 3 – Ausgabe für Tablet und Verteilung ✅

Umgesetzt am 30.11.2026 (Reiter „3. Export" und „4. Besetzung").

| Funktion | Umsetzung |
|---|---|
| **Vollständigkeitsprüfung** | gegen die Besetzungsliste im PDF und gegen die eigene Besetzung; im Prüfbericht und als CSV |
| **Übersicht als CSV** | `Übersicht.csv`, Semikolon und UTF-8 mit BOM (öffnet direkt in Excel) |
| **Dateinamen-Vorlage** | Platzhalter, Deutsch/Englisch, B/Bb |
| **PDF-Metadaten** | Titel, Komponist (Mehrheit über alle Seiten), Stimme |
| **Für Tablets optimieren** | Schwarzweiß mit Lichtausgleich und Randbeschnitt, 3- bis 25-mal kleinere Dateien |
| **Mappen pro Stimme** | alle Stücke in Programmreihenfolge, Lesezeichen pro Stück |
| **Verteilung pro Musiker** | Ordner pro Musiker, optional persönliche Mappe; mehrere Stimmen pro Musiker möglich |

Offen: Ob forScore/MobileSheets die Metadaten-Felder genau so übernehmen, ist nicht auf einem Tablet geprüft.

## Phase 4 – Erkennung verbessern (teilweise ✅)

| Funktion | Stand |
|---|---|
| **Aus Korrekturen lernen** | ✅ Korrekturen bleiben pro Stück erhalten, falsch gelesene Schreibweisen werden gelernt, Testfälle per `tools/evaluate_corrections.py` |
| **Zwei Stimmen untereinander auf einer Seite** | ✅ Option „Ganze Seiten lesen"; ohne wiederholten Titel zur Prüfung markiert |
| **Lokales KI-Modell (Ollama)** | später – vorbereitet im Branch `feature/local-ai` (gegen simulierten Server getestet, nicht mit echtem Modell) |
| **Handschriftliche Stimmbezeichnungen** | später, über das KI-Modell |

**Jetzt:** Rückmeldungen der Nutzer sammeln, bevor weitere Funktionen dazukommen.

## Phase 5 – Betrieb und Weitergabe

| Funktion | Nutzen | Aufwand |
|---|---|---|
| **Automatischer Build** ✅ | GitHub Actions baut bei jedem Tag `v*` die `.exe` und legt ein Release mit Quellcode-Archiv, Fremdlizenzen und Prüfsummen an; Version in `pdf_notes/version.py`, auch im Dialog „Über“ | S |
| **Versionsnummer und Update-Hinweis** | App zeigt an, wenn es eine neue Version gibt | S |
| **Code-Signatur** | Keine SmartScreen-Warnung mehr (Zertifikat ca. 100–300 €/Jahr) | S |
| **Ordner überwachen** | Neue PDFs in einem OneDrive-Ordner automatisch verarbeiten | M |
| **Web-App** | Nutzung im Browser ohne Installation; Kern bleibt gleich, braucht Server und Login | L |

## Phase 6 – Capellio Extract: Oberfläche im Capellio-Design

Begonnen am 30.11.2026: neues Design (Inter, Capellio-Farben, hell/dunkel), drei Schritte Noten → Prüfen → Export,
Besetzung und Einstellungen als Seitenpanels.

| Funktion | Nutzen | Aufwand |
|---|---|---|
| **Aktionsleiste unten** ✅ | In jedem Schritt steht die Hauptaktion („Weiter“, „Exportieren“) an derselben Stelle, in Messing auf dunkler Leiste | S |
| **Klickbare Statusangaben** ✅ | Ein Klick auf „⚠ 2“ oder „1 fehlt“ zeigt sofort die betroffene Seite bzw. Stimme (Schrittleiste, Dateiliste, Aktionsleiste, Kennzahlen im Export: „fehlt“ zeigt den Musiker in der Exportvorschau, „Warnungen“ springt zur ersten Warnung im Prüfbericht) | S |
| **Prüfen als Kontrolle** ✅ | Filter (Alle / Zu prüfen / Erkannt), Suche, Stück für Stück blättern, Stück-Informationen; sichtbar, wenn nichts zu tun ist | M |
| **Exportvorschau** ✅ | Vor dem Export sehen, welche Dateien in welchen Ordnern entstehen, wer welche Stimmen bekommt und welche Metadaten geschrieben werden; Grundlage: Export erst planen, dann schreiben | M |
| **Seiten drehen** ✅ | In „Prüfen“ eine ganze Seite mit ↺/↻ um 90° drehen, wenn die automatische Drehungserkennung (Phase 2) danebenliegt; die Seite wird neu gelesen, die Drehung als Korrektur gemerkt und im Export übernommen. Bereiche geteilter Seiten lassen sich nicht drehen | S–M |
| **Doppelseiten teilen** ✅ | A3-Scans mit zwei Seiten nebeneinander werden zu einzelnen A4-Seiten (Erkennung am leeren Bund, leere Hälften entfallen); besser auf dem Tablet, abschaltbar für den A3-Druck | M |
| **Instrumente umbenennen** ✅ | Eigene Bezeichnungen (Kornett → Flügelhorn, Bass → Tuba) als Einstellung; Kornett = Flügelhorn zusätzlich fest als gleichwertig bei der Verteilung | S |
| **Drag & Drop** ✅ | Dateien und Ordner ins Fenster ziehen, in jedem Schritt (`tkinterdnd2` 0.4.3, tkdnd im Build enthalten); während Analyse/Export abgelehnt | S |
| **Prüfen während der Analyse** ✅ | Bei mehreren Dateien oder Ordnern erscheint jedes fertig analysierte Stück sofort in „Prüfen“; man korrigiert die ersten Stücke, während die restlichen noch laufen. Export erst, wenn alles analysiert ist. Details unten | M |

### Prüfen während der Analyse: Analyse (30.11.2026)

**Wunsch:** Beim Einlesen mehrerer Dateien oder Ordner die Probleme der schon fertigen Stücke ansehen und bearbeiten,
statt auf das Ende der ganzen Analyse zu warten.

**Gut machbar, weil:** Die Analyse arbeitet die Stücke ohnehin nacheinander ab, und jedes Stück ist für sich fertig
(`gui.py`, `analyze()` → `work()`). Die Ergebnisse werden bisher nur gesammelt und erst am Ende mit `review.load()`
übergeben. Sie können stattdessen einzeln an die Oberfläche gehen.

**Was zu tun ist:**

1. **Stücke einzeln übergeben:** Nach jedem Stück `post()` an die Oberfläche, `ReviewPanel` bekommt `add_result()`.
   Das hängt das Stück an, ohne Auswahl, Filter, Suche und Vorschau zurückzusetzen (anders als `load()`).
   Den Index in `result_index` gleich mitführen, damit ein Klick auf die Statusspalte schon während der Analyse funktioniert.
2. **Schritt 2 früh freigeben:** „Prüfen“ ist offen, sobald das erste Stück da ist. Das „⚠ n“ in der Schrittleiste
   zählt mit. Am Ende der Analyse nicht mehr automatisch nach „Prüfen“ springen, wenn man schon dort ist.
3. **Vorschau trotz laufender Analyse (der eigentliche Knackpunkt):** PyMuPDF ist nicht threadsicher. Deshalb zeigt
   `show_preview()` während `busy` keine Seite. Lösung: eine gemeinsame Sperre für alle PyMuPDF-Aufrufe (Analyse-Thread
   und Vorschau). Die Vorschau wartet dann höchstens, bis die Analyse eine Seite fertig gerendert hat. Die OCR selbst
   (Tesseract in eigenen Prozessen) braucht die Sperre nicht.
4. **Zwei Arten von „beschäftigt“ trennen:** Analyse läuft (Prüfen erlaubt, Export gesperrt) und kurze
   Arbeiten im Prüfschritt (Seite drehen → neu lesen, `review.py` nutzt dafür ebenfalls `set_busy`). Drehen während der Analyse
   entweder in die Warteschlange stellen oder erst danach erlauben.
5. **Gelernte Korrekturen:** Der Analyse-Thread arbeitet mit einer Kopie des Korrektur-Gedächtnisses. Was man an den ersten
   Stücken korrigiert, wirkt erst bei der nächsten Analyse. Das ist hinnehmbar. Besser wäre, die Kopie vor jedem Stück neu zu ziehen.
6. **Export und Besetzungsprüfung** bleiben bis zum Ende gesperrt. Die Exportvorschau baut sich erst danach auf.

**Risiken:** Die Oberfläche wird spürbar langsamer, solange OCR alle Kerne belegt. Ggf. einen OCR-Worker weniger
nehmen, solange man prüft. Beim Testen mit großen Ordnern (20+ Stücke) auf Hänger achten (Sperre, Ereignis-Warteschlange).

**Aufwand:** M (2–3 Tage), davon etwa die Hälfte für die PyMuPDF-Sperre und das Testen.

**Umgesetzt:** Stücke gehen einzeln per `post()` an `ReviewPanel.add_result()` (Auswahl, Filter, Suche bleiben), `result_index` wird pro Stück gepflegt; Schritt 2 ist ab dem ersten Stück offen (Badge zählt live, kein automatischer Wechsel), Schritt 3 und „Weiter zum Export“ bleiben bis zum Ende gesperrt, `exporter.load()` und der Sprung nach „Prüfen“ (nur wenn man noch auf Schritt 1 steht) erst in `_analysis_done`. Neue modulweite Sperre `FITZ_LOCK` (`fitzlock.py`, RLock) um alle PyMuPDF-Zugriffe der Analyse (`sources`, `ocr`, `spreads`, `core`) und der Vorschau; gesperrt wird pro Seite bzw. Render-Aufruf, die OCR läuft ohne Sperre. `app.analyzing` (Prüfen erlaubt) ist von `app.busy` (Export, Drehen) getrennt; Drehen ist während der Analyse deaktiviert („Nach der Analyse möglich“), Drag & Drop und neue Analyse bleiben gesperrt. Das Korrektur-Gedächtnis wird vor jedem Stück frisch gezogen (Snapshot im Tk-Thread, der Analyse-Thread wartet darauf). Offen: Zeitmessung und Test mit großen Ordnern (20+ Stücke) auf echter Hardware, OCR-Worker bei geöffneter Prüfansicht nicht reduziert; der Export selbst nutzt `FITZ_LOCK` nicht (läuft nie parallel zur Analyse).

## Später (ferne Zukunft)

| Funktion | Anmerkung |
|---|---|
| **Tastenkürzel** | Seiten mit ↑/↓ wählen, Enter übernimmt, Leertaste vergrößert die Vorschau; Kürzel in der Fußleiste anzeigen |
| **Sammelbearbeitung** | Mehrere Seiten markieren und gemeinsam als Folgeseite, ignoriert oder einem Instrument zuordnen |
| **Bearbeiter** | Neben dem Komponisten erkennen, anzeigen und in die PDF-Metadaten schreiben |
| **Scharfe Darstellung bei Windows-Skalierung** | App als DPI-bewusst anmelden; Abstände und Bilder müssen dann mitskalieren |
| **Exportgröße schätzen** | „ca. 18 MB“ vor dem Export; schwierig, weil die Tablet-Optimierung die Größe stark verändert |

## Empfohlene Reihenfolge

1. Phase 1 komplett: Sie löst die drängendsten Probleme (Vorschau, unbekannte Seiten) und schafft die Oberfläche, in die die meisten späteren Funktionen eingebaut werden.
2. Bilder als Eingabe und Drehung erkennen (Phase 2): kleiner Aufwand, großer Nutzen.
3. Vollständigkeitsprüfung, PDF-Metadaten und Mappen pro Instrument (Phase 3): passen direkt zum Tablet-Einsatz.
4. Aus Korrekturen lernen, danach bei Bedarf das Vision-Modell (Phase 4).
