# Plan für Version 0.2

Stand: 7. Dezember 2026. Status: umgesetzt und installiert. Nur der Diagnose-Export ist am echten System noch nicht ausprobiert.

## Ziel

| Nr. | Feature | Ergebnis in Home Assistant |
|---|---|---|
| 1 | Vergleichswert | 3 Sensoren: Abweichung in % für Heizung, Warmwasser und Kaltwasser |
| 2 | Aktualität | 2 Diagnosesensoren: Berichtsmonat und letzter Abruf |
| 3 | Diagnose-Export | Download unter „Geräte & Dienste“, ohne persönliche Daten |

Bestehende Sensoren, Statistiken und das Energie-Dashboard bleiben unverändert.

## Reihenfolge

1. **Stand 0.1 committen**, damit es einen Rückweg gibt.
2. **Aktualität** umsetzen. Der Diagnose-Export nutzt den Zeitpunkt des letzten Abrufs.
3. **Diagnose-Export** umsetzen. Er hilft, falls Schritt 4 Probleme macht.
4. **Vergleichswert** umsetzen und per Prüfskript am echten Konto testen.
5. **Abschluss:** Version auf 0.2.0, alle Tests, Doku, Installation.

## 1. Vergleichswert

**Anzeige:** z. B. „Heizung gegenüber Normwert: −20 %“. Negativ heißt weniger verbraucht. Gerechnet wird mit dem letzten Monat:

`(eigener Verbrauch / Vergleichswert − 1) × 100`

**Der Vergleich ist nicht überall derselbe**, deshalb unterscheiden sich die Namen:

| Verbrauchsart | Anfrage (`refObject`, Ansicht) | Vergleich mit | Sensorname |
|---|---|---|---|
| Heizung | `DIN_AVG`, `100EH` | Normwert | Heizung gegenüber Normwert |
| Warmwasser (kWh) | `DIN_AVG`, `200` | Normwert | Warmwasser gegenüber Normwert |
| Kaltwasser | `UPPER_LEVEL`, `300` | Durchschnitt, vermutlich des Gebäudes | Kaltwasser gegenüber Durchschnitt |

Der Normwert der Heizung folgt in unserer Aufzeichnung einer festen Verteilung über das Jahr (November 12 %, Oktober 8 %, Juni bis August je 1,3 %). Das tatsächliche Wetter geht also offenbar nicht ein: In einem kalten Monat liegt man leichter darüber.

**Umsetzung**

- `portal/client.py`: je Verbrauchsart ein weiterer `readData`-Aufruf mit der Ansicht ohne Räume. Bisher wird `NOREF` abgefragt und `REF` verworfen.
- `models.py`: Vergleichswerte je Monat in `Consumption`.
- `sensor.py`: drei Sensoren mit den Attributen `month`, `reference` (Vergleichswert) und `provisional`.

**Sonderfälle**

- Vergleich oder eigener Wert fehlt, oder der Vergleich ist 0: Sensor zeigt „unbekannt“.
- Die Ansicht wird nicht angeboten: kein Sensor.
- Unerwartete Antwort auf die Vergleichsanfrage: Verbrauchswerte trotzdem aktualisieren und das Problem protokollieren.

**Fertig, wenn** die Vergleichswerte im Prüfskript mit dem Portal übereinstimmen.

## 2. Aktualität

| Sensor | Wert | Beispiel |
|---|---|---|
| Berichtsmonat | Neuester Monat, für den mindestens ein Wert vorliegt | `2026-11` |
| Letzter Abruf | Zeitpunkt des letzten erfolgreichen Abrufs | vor 3 Stunden |

**Umsetzung:** Der Zeitpunkt wird in `coordinator.py` gespeichert, die Sensoren kommen in `sensor.py`. „Letzter Abruf“ bleibt auch dann sichtbar, wenn ein Abruf scheitert, denn gerade dann wird er gebraucht.

**Mögliche Automation** (Entitäts-ID und Benachrichtigungsdienst anpassen):

```yaml
triggers:
  - trigger: state
    entity_id: sensor.minol_berichtsmonat
    not_from: ["unknown", "unavailable"]
    not_to: ["unknown", "unavailable"]
actions:
  - action: notify.notify
    data:
      message: "Neue Minol-Werte für {{ trigger.to_state.state }}"
```

Ersetzt Minol später einen Ersatzwert durch einen gemessenen, ändert sich der Berichtsmonat nicht, und es kommt keine Nachricht.

**Fertig, wenn** ein neuer Monat den Berichtsmonat ändert und ein gescheiterter Abruf den Zeitpunkt nicht verändert.

## 3. Diagnose-Export

Neue Datei `diagnostics.py`. Exportiert wird nur, was ausdrücklich aufgeführt ist. Neue Felder können so nicht versehentlich mit hinausgehen.

| Enthalten | Nicht enthalten |
|---|---|
| Zeitpunkt des letzten Abrufs, letzter Fehler | E-Mail, Passwort, Cookies |
| Im Portal angebotene Ansichten und Monate | Nutzernummer, Adresse, Name der Einrichtung |
| Je Verbrauchsart: Einheit, Anzahl Räume und Zähler | Raumnamen, Zählernummern |
| Je Monat: Wert vorhanden ja/nein, Statuskennzeichen | Verbrauchswerte, Zählerstände |

Der Export muss auch funktionieren, wenn die Einrichtung gescheitert ist.

**Fertig, wenn** ein Test belegt, dass keine der ausgeschlossenen Angaben im Export vorkommt.

## Tests

- **Portal:** Vergleichswerte lesen, fehlende Ansicht, unerwartete Antwort
- **Home Assistant:** Berechnung, fehlender Vergleich und Vergleich 0, neuer Monat, gescheiterter Abruf, Export mit und ohne geladene Integration
- **Bestehende 35 Tests** müssen weiter bestehen

## Installation

Ordner `custom_components/minol` ersetzen und Home Assistant neu starten. Eine neue Einrichtung ist nicht nötig.

## Nicht in 0.2

HACS-Veröffentlichung, Kosten und Monatswerte je Zähler.
