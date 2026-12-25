# Zählwerk: Design Guide

Werte und Klassen stehen in [`watermeter/static/zaehlwerk.css`](../../watermeter/static/zaehlwerk.css). Die Zahlen in den Beispielen sind erfunden.

## Abweichungen in der Umsetzung

Die Umsetzung weicht an fünf Stellen von diesem Dokument ab. Die Nummern verweisen auf `design.md` der Änderung `rework-ui-zaehlwerk` in `openspec/`.

- **Register (D4):** Die Zahl der Stellen ist einstellbar, je 1 bis 6 Ziffern und Zeiger. Statt des festen Rasters aus 3 + 4 Spalten gibt es gleich breite Spalten, und die Rollenziffer wächst mit der Rollenbreite. Der Zählerstand hat so viele Nachkommastellen, wie der Zähler Zeiger hat; vier sind es nur bei vier Zeigern.
- **Status (D7):** Die sichtbare Statuszeile trägt kein `role="status"`, weil sie bei jeder Aktualisierung ersetzt und dann erneut vorgelesen würde. Ein unsichtbares Element außerhalb bekommt den Text nur, wenn er sich ändert.
- **Auto-Refresh (D8):** Unter Config lässt sich der Abstand einstellen, aber nicht abschalten. Eine Seite, die unbemerkt stehen bleibt, zeigt irgendwann einen falschen Stand.
- **ROI-Overlays (D13):** Linien im Kamerabild haben in beiden Themes die Farbe `#86c8d1` mit dunkler Kontur. Das `cabinet` des hellen Themes ist selbst dunkel und verschwindet auf dunklen Bildteilen.
- **Breite der ROI-Seite (D13):** 1240px statt 1040px, damit das Kamerabild neben der Schrittliste groß bleibt.

## Leitidee

Die Vorlage ist der Zähler selbst. Schwarze Rollen zeigen ganze Kubikmeter, Rot zeigt die Nachkommastellen, das Panel bleibt neutral. Vom analogen Oszilloskop kommt die Ordnung: Anzeige zuerst, Bedienung daneben, jede Gruppe mit einer Funktion.

Drei Sätze entscheiden im Zweifel:

- **Der Messwert ist die Seite.** Alles andere erklärt oder verändert ihn.
- **Jede Ziffer zeigt ihren Beleg.** Der Kameraausschnitt steht direkt unter der Stelle, die er liefert.
- **Farbe ist Information.** Wer eine Farbe nicht begründen kann, nimmt `ink` oder `ink-2`.

## Was jetzt billig wirkt und was es ersetzt

| Heute | Ersatz |
|---|---|
| Blau-violetter Verlauf hinter dem Messwert | `Register` auf `panel`, ohne Karte und ohne Verlauf |
| Emoji als Logo und Icon (Welle, Uhr, Lupe, Warnschild) | Lucide-Icons oder gar kein Icon |
| Grünes „OK“ und oranges „WARNING“ gleichzeitig | eine `Status`-Zeile mit genau einem Zustand |
| `2026-01-15T11:30:45.123456` | „15 Jan 2026, 12:30:45“ in Ortszeit, dazu das Alter |
| `analog_1/analog_2 inconsistent (0.40)` | Satz mit Stelle, Istwert, Erwartung und nächstem Schritt |
| Grüne 99,x-%-Balken unter jeder Stelle | Rohwert; Konfidenz nur, wenn sie unter der Schwelle liegt |
| Karten in Karten, überall gerundet und umrandet | Abstand und Überschrift; `plate` nur für Bedienbares und Meldungen |
| Blau, Grün, Violett, Orange und Rot auf einer Seite | ein Aktionston, ein Prüfton, Rot nur für Nachkommastellen |
| Abgeschnittene Unterlängen in „Training“ und „Config“ | 18px Zeilenhöhe in der `Rail`, kein `overflow: hidden` |

## Farbe

- **`panel`** ist der Grund jeder Seite, **`plate`** liegt darauf, **`well`** ist vertieft (Balkenspur, leere Bildfläche).
- **`cabinet`** markiert die eine Hauptaktion pro Ansicht, dazu Links und Fokusring. Nie für Deko oder Diagramme.
- **`pointer`** gehört den Nachkommastellen im Register und dem Zeiger in Skizzen. Rot heißt hier nie Fehler.
- **`check`** heißt „bitte ansehen“. Es braucht immer ein Wort daneben.
- **Normalzustand hat keine Farbe.** Grün gibt es nicht. Wenn nichts zu tun ist, sagt das der Text.
- **Fehler** sind invertiert: `ink` als Fläche, `plate` als Schrift. Das ist lauter als jede Farbe und bleibt bei Farbfehlsichtigkeit lesbar.

Hell und dunkel sind gleichwertig. Die Rollen bleiben in beiden schwarz, die Nachkommastellen rot.

## Schrift

**B612** wurde für Cockpit-Anzeigen entwickelt und ist unter der SIL Open Font License frei. **B612 Mono** steht überall, wo Zahlen verglichen werden. Mehr Schriften gibt es nicht.

- Beide Schriften als WOFF2 im Projekt ausliefern, nicht über ein CDN. Das Gerät läuft oft ohne Internet, und beim Laden von Google Fonts geht die IP der Besucher an einen Dritten.
- Fünf Größen: `page-title`, `section`, `body`, `caption`, `data`. Dazu die Rollenziffern.
- Hierarchie entsteht über Größe und Abstand. Keine Versalien, keine gesperrten Labels, keine zentrierten Textblöcke.

## Raum und Form

- Abstände nur aus der Skala `space-1` bis `space-6`. Innerhalb einer Gruppe höchstens `space-3`, zwischen Gruppen mindestens `space-5`.
- Inhalt links ausgerichtet, maximal 1040px breit. Rest bleibt leer.
- `radius-1` für Rollen und Bilder, `radius-2` für Bedienelemente. Größer wird nichts.
- Einziger Schatten ist `recess`, und nur auf Rollen. Schweben, Glühen und Glas gibt es nicht.
- Keine imitierten Schrauben, Metallflächen oder Drehknöpfe.

## Zahlen und Zeit

- Zählerstand immer mit vier Nachkommastellen und Einheit: `12.3000 m³`. Verbrauch unter 1 m³ in Litern.
- Dezimalzeichen folgt der UI-Sprache, auf allen Seiten gleich. Zahlenfelder als `type="text" inputmode="decimal"`, Punkt und Komma annehmen. Damit verschwindet das gemischte `0,0003` in der englischen Oberfläche.
- Zeit in Ortszeit, Sekunden ja, Mikrosekunden nein. ISO 8601 mit Zone bleibt für API, MQTT und Logs.

## Sprache

Oberfläche auf Englisch, Satzschreibung. Ein Button sagt, was passiert: „Read now“, „Set reading“. Interne Namen wie `analog_1` erscheinen nur im Config-Editor; sonst heißt die Stelle A1.

Eine Meldung beantwortet drei Fragen: Was ist auffällig? Gilt der Wert? Was kann ich tun?

> **Accepted, but A1 needs a look**
> A1 reads 3.40. A2 is at 8.00, which puts A1 near 3.80.

## Icons

Lucide, 20px, Strichstärke 1.75, `currentColor`. Das Set passt zur bestehenden Navigation. Ein Icon steht nie allein, außer sein Button hat ein `aria-label`. Emoji sind in der Oberfläche tabu.

## Bewegung

Nur wenn sich der Messwert ändert, rollt die betroffene Ziffer einmal in 200ms weiter. Bei `prefers-reduced-motion` wechselt sie sofort. Sonst bewegt sich nichts.

## Zugänglichkeit

- Text mindestens 4,5:1, Ränder von Bedienelementen und Icons mindestens 3:1, in beiden Themes.
- Touch-Ziele mindestens 44px. Fokusring 2px in `cabinet`, nie entfernen.
- Das Register hat `role="img"` und ein `aria-label` mit dem ganzen Wert, sonst liest der Screenreader Einzelziffern.

## Farbwerte

| Token | Hell | Dunkel | Verwendung |
|---|---|---|---|
| `panel` | `#dde1df` | `#1a1e1f` | Seitengrund. Neutrales Gerätegrau. |
| `plate` | `#f5f6f4` | `#252a2b` | Bedienelemente, Meldungen, Rail. Liegt auf panel. |
| `well` | `#c5cbc8` | `#0f1213` | Vertiefungen: Balkenspur, leere Bildfläche, Hover von Buttons. |
| `ink` | `#15191a` | `#eceeea` | Text und aktive Navigation. Lesbar auf panel, plate, well, check-tint. Als Fläche: Fehlerzustand mit plate als Schrift. |
| `ink-2` | `#4a5355` | `#a9b2af` | Nebentext auf panel und plate, Füllung der Datenbalken. |
| `line` | `#b4bcb9` | `#3b4344` | Trennlinien und Ränder von Meldungen. Nur gliedernd, nie einziges Merkmal eines Bedienelements. |
| `line-strong` | `#69736f` | `#7f8a88` | Rand von Buttons und Feldern auf panel und plate (mindestens 3:1). |
| `roller` | `#15181a` | `#070909` | Zahlenrolle für ganze Kubikmeter. In beiden Themes schwarz. |
| `roller-ink` | `#f4f4ee` | `#f4f4ee` | Ziffer auf roller. |
| `roller-dim` | `#8d9490` | `#8d9490` | Führende Null auf roller. |
| `pointer` | `#a81b27` | `#ad1f2a` | Nachkommastellen und Zeiger, wie am Zähler. Nie für Fehler oder Löschen. |
| `on-pointer` | `#ffffff` | `#ffffff` | Ziffer auf pointer. |
| `cabinet` | `#1c5862` | `#86c8d1` | Hauptaktion, Links, Fokusring. Einmal pro Ansicht als Fläche. |
| `cabinet-hover` | `#13434b` | `#a3d8df` | Hover der Hauptaktion. |
| `on-cabinet` | `#ffffff` | `#0c2024` | Schrift auf cabinet und cabinet-hover. |
| `check` | `#8a4b00` | `#f0b545` | Prüfen: Markierung einer auffälligen Stelle oder zu kleinen Klasse. Immer mit Text. |
| `on-check` | `#ffffff` | `#1f1400` | Schrift auf check. |
| `check-tint` | `#f3dfb4` | `#3d3218` | Fläche einer Prüfmeldung, Schrift in ink. |
| `check-line` | `#8a4b00` | `#f0b545` | Rand einer Prüfmeldung. |

## Komponenten

### Register

Der Zählerstand als Zahlenrollen, jede Stelle mit ihrem Beleg darunter. Das ist das Erkennungsmerkmal der Oberfläche.

**Liefert die App:** Ziffer, Ausschnitt, Rohwert und Stellenwert je Spalte.

- `.dec` für Nachkommastellen, `.lead` für führende Nullen, `.unit` für die Einerstelle (setzt den Dezimalpunkt), `.check` für die auffällige Stelle.
- Genau eine Stelle markieren: die, an der etwas zu tun ist.
- Höchstens einmal pro Seite. Für kleine Werte `data` verwenden.
- `role="img"` mit dem ganzen Wert als `aria-label` setzen.

### Status

Eine Zeile für den einen gültigen Zustand der Ablesung: angenommen, prüfen oder Fehler.

**Liefert die App:** Zustand, Kurzsatz, Erklärung.

- Nie zwei Status gleichzeitig. Es gewinnt Fehler vor Prüfen vor Angenommen.
- `role="status"` für laufende Meldungen.
- Erklärung nennt Stelle, Werte und nächsten Schritt.

### DataBars

Vergleicht Mengen pro Klasse, mit der Zahl am Zeilenende.

**Liefert die App:** Name, Wert, Maximum der Gruppe.

- Ein Ton pro Diagramm. `.low` nur unter einer festgelegten Mindestmenge.
- Ausreißer wie NAN aus der Skala nehmen und im Text nennen.
- Balken beginnen bei null.

### Button

Löst eine Aktion aus und benennt sie.

- `.primary` einmal pro Ansicht.
- Deaktiviert ist flach und leiser als aktiv.
- Eingriffe in den Zählerstand sind normale Buttons mit Bestätigung: „Change 12.3000 to 12.5000? The next reading is checked against the new value.“ Rot bleibt den Nachkommastellen.

### Rail

Hauptnavigation mit Icon und Text. Aktiv ist invertiert.

- Zeilenhöhe 18px, damit g und j nicht abgeschnitten werden.
- Das heutige „Auto“ (vermutlich die Theme-Umschaltung) und Logout gehören unter Account.
- `aria-current="page"` steuert die Darstellung.

### Field

Eingabe mit Label darüber und Werten in B612 Mono.

- Dezimalwerte als `type="text" inputmode="decimal"`, Punkt und Komma annehmen.
- Kein Platzhalter als Ersatz für Label oder Hinweis.
- Fehler: `aria-invalid="true"` und ein Satz darunter.

### Keypad

Direkteingabe beim Labeln, per Tastatur, Maus und Touch.

- Ein Druck speichert und zeigt das nächste Bild.
- Dazu gehört immer ein sichtbares „Undo“.

## Regeln pro Seite

### Home

1. Kopf: Name des Zählers, Zeit der Ablesung, „Read now“.
2. `Register` über die volle Inhaltsbreite, Belege darunter.
3. Eine `Status`-Zeile.

- Auto-Refresh ist eine Einstellung und wandert nach Config. Auf Home reicht das Alter des Werts.
- Titel ist der Name des Zählers, nicht „AI Water Meter Dashboard“. „AI“ ist hier kein Nutzen, den man ansagen muss.
- Klick auf einen Ausschnitt öffnet ihn groß. Die Lupen-Buttons verdecken heute den Bildinhalt und entfallen.
- Ausschnitte der Ziffern in der Anzeige aufhellen (`filter`), das Bild für das Modell bleibt unverändert.
- Sinnvolle Ergänzung, falls die Historie gespeichert ist: Verbrauch pro Stunde der letzten 24 Stunden als `DataBars`.

### Label

- Bild links, Eingabe rechts. Heute liegt das Eingabefeld unter dem sichtbaren Bereich.
- `Keypad` statt Textfeld. Tasten 0–9 und N funktionieren direkt, Enter entfällt. Der abgeschnittene Platzhalter „0-9 or N“ verschwindet damit.
- „Undo“ und „Skip“ immer sichtbar, denn Tempo erzeugt Fehlklicks.
- Der Hinweis zur Eingabe ist normaler Text, keine Warnfläche.
- Offene Bilder als Zahl. Die drei leeren Fortschrittsbalken entfallen, solange es kein Ziel gibt.

### Training

- Beide Diagramme als `DataBars` mit gleicher Zeilenhöhe und einem Ton.
- NAN aus der Ziffernskala herausnehmen und als eigene Zeile nennen. NAN hat oft ein Vielfaches der Bilder einer Ziffer und staucht sonst alle anderen.
- `check` nur für Klassen, die unter einer festgelegten Mindestmenge liegen.
- Reihenfolge: Datenlage, Trainingsparameter, Lauf. „Getting started“ nur zeigen, solange keine Daten vorhanden sind.
- „Training: Idle“ wird zur `Status`-Zeile beim Startknopf.

### ROI

- Das Kamerabild ist die Seite. Schritte als schmale Liste daneben, nicht als vier Karten darüber.
- Nur der aktive Schritt ist markiert (`ink`). Vier grüne Rahmen sagen nichts aus.
- Overlays: 2px Linie in `cabinet` mit dunkler Kontur, Beschriftung mindestens 13px. Der aktive Bereich ist gefüllt, inaktive sind nur umrandet.
- Fragezeichen unter den Vorschaubildern durch „Not read yet“ oder den gelesenen Wert ersetzen.
- Alter des Referenzbilds anzeigen. Sonst fällt nicht auf, dass es einen älteren Zählerstand zeigt als Home.

### Calib

Von dieser Seite lag kein Screenshot vor. Es gelten die Grundregeln: Zifferblatt groß, gemessener und korrigierter Winkel nebeneinander in `data`, eine Hauptaktion.

### Config

- Reihenfolge: Einstellungen, `config.yaml`, zuletzt Eingriffe in den Zählerstand. Heute steht die „Danger Zone“ über dem Editor.
- Die Eingriffe heißen „Correct the reading“. Buttons neutral, die Bestätigung zeigt alten und neuen Wert.
- „Save config“ ist nur bei Änderungen aktiv. Der deaktivierte Zustand ist flach; heute ist er heller als die aktiven Buttons daneben.
- Editor-Theme an `plate`, `ink` und `cabinet` anpassen, Schrift B612 Mono.

### Reihenfolge der Umsetzung

1. Tokens und Schriften einbinden, Verläufe und Emoji entfernen.
2. Home mit Register und einer Statuslogik.
3. Rail und Buttons auf allen Seiten.
4. Label, danach Training.
5. ROI und Config.
