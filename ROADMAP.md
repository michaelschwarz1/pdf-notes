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

## Phase 3 – Ausgabe für Tablet und Verteilung

Ziel: Fertige Stimmen ohne Nacharbeit in die Tablet-Notenapp bzw. an die Musiker.

| Funktion | Nutzen | Aufwand |
|---|---|---|
| **Vollständigkeitsprüfung** | Abgleich mit der Besetzungsliste im PDF: „fehlt: 3. Horn in F" (wie bei Bugler's Holiday) | S |
| **Übersicht als CSV/Excel** | Welche Stimmen gibt es zu welchem Stück? | S |
| **Dateinamen-Vorlage** | z. B. `{Instrument} {Stimme} - {Titel}`; Wahl B/Bb, deutsch/englisch | S |
| **PDF-Metadaten** | Titel, Komponist, Instrument in die PDF schreiben (forScore und MobileSheets lesen sie aus) | S |
| **Für Tablets optimieren** | Ränder zuschneiden, Kontrast verbessern, Dateigröße verkleinern | M |
| **Mappen pro Instrument** | Alle Stücke eines Programms (z. B. „Jahresprogramm 2026") pro Stimme in **einer** PDF, in Programmreihenfolge | M |
| **Verteilung pro Musiker** | Besetzung pflegen (Name → Stimme); Export legt je Musiker einen Ordner an; Stimmen wie „1.+2." landen bei beiden | M |

## Phase 4 – Erkennung verbessern

Ziel: Weniger Korrekturen, auch bei schwierigen Vorlagen.

| Funktion | Nutzen | Aufwand |
|---|---|---|
| **Aus Korrekturen lernen** | Korrekturen aus Phase 1 speichern: als neue Testfälle und als Zuordnung „OCR-Text → Stimme" für das nächste Mal | M |
| **Lokales Vision-Modell (optional)** | Nur für unsichere Seiten ein KI-Modell über Ollama befragen, offline, nutzt die Grafikkarte | L |
| **Zwei Stimmen an verschiedenen Stellen einer Seite** | Zweite Stimmbezeichnung mitten auf der Seite erkennen | M |
| **Handschriftliche Stimmbezeichnungen** | Über das Vision-Modell | – |

## Phase 5 – Betrieb und Weitergabe

| Funktion | Nutzen | Aufwand |
|---|---|---|
| **Automatischer Build** | GitHub Actions baut die `.exe` bei jedem Release; Quellcode-Angebot für die AGPL gleich mit erledigt | S |
| **Versionsnummer und Update-Hinweis** | App zeigt an, wenn es eine neue Version gibt | S |
| **Code-Signatur** | Keine SmartScreen-Warnung mehr (Zertifikat ca. 100–300 €/Jahr) | S |
| **Ordner überwachen** | Neue PDFs in einem OneDrive-Ordner automatisch verarbeiten | M |
| **Web-App** | Nutzung im Browser ohne Installation; Kern bleibt gleich, braucht Server und Login | L |

## Empfohlene Reihenfolge

1. Phase 1 komplett: Sie löst die drängendsten Probleme (Vorschau, unbekannte Seiten) und schafft die Oberfläche, in die die meisten späteren Funktionen eingebaut werden.
2. Bilder als Eingabe und Drehung erkennen (Phase 2): kleiner Aufwand, großer Nutzen.
3. Vollständigkeitsprüfung, PDF-Metadaten und Mappen pro Instrument (Phase 3): passen direkt zum Tablet-Einsatz.
4. Aus Korrekturen lernen, danach bei Bedarf das Vision-Modell (Phase 4).
