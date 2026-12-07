# Implementierung der Minol-Integration

Stand: 7. Dezember 2026, Version 0.4.1

Die Integration liest Monatswerte für Heizung, Warm- und Kaltwasser aus dem Minol-Kundenportal. Sie legt daraus Sensoren an und importiert die Historie für das Energie-Dashboard. Version 0.4.1 ist noch nicht am echten System erprobt, 0.4.0 läuft auf Home Assistant 2026.12.0 mit einem echten Minol-Konto.

Warum es eine eigene Integration gibt, steht in der [Analyse bestehender Projekte](analyse-bestehende-projekte.md).

## Aufbau

```mermaid
flowchart LR
    P[Minol-Portal] --> C[portal/<br>Anmeldung und Abruf]
    C --> M[models.py<br>Datenmodell]
    M --> K[coordinator.py<br>alle 12 Stunden]
    K --> S[sensor.py<br>Sensoren]
    K --> T[statistics.py<br>Langzeitstatistik]
    T --> E[Energie-Dashboard]
```

Alles unter `custom_components/minol/`:

| Datei | Aufgabe |
|---|---|
| `portal/http.py` | HTTP-Zugriff, nur auf Portal und Anmeldedienst |
| `portal/auth.py` | Anmeldung |
| `portal/client.py` | Abruf und Umwandlung der Verbrauchsdaten |
| `models.py` | Datenmodell, unabhängig von der Quelle |
| `errors.py` | Fehlerklassen |
| `coordinator.py` | Regelmäßiger Abruf |
| `sensor.py` | Sensoren und Geräte |
| `statistics.py` | Import der Monatshistorie |
| `diagnostics.py` | Diagnose-Export |
| `config_flow.py` | Einrichtung und erneute Anmeldung |
| `translations/` | Texte auf Deutsch und Englisch |
| `icons.json` | Icons der Sensoren |
| `brand/` | Icon der Integration, erzeugt mit `scripts/make_icon.py` |

`portal/`, `models.py` und `errors.py` benötigen kein Home Assistant. Deshalb laufen Prüfskript und Portaltests auch ohne, und eine zweite Datenquelle wie die Minol-App ließe sich ergänzen. Damit das so bleibt, importiert `__init__.py` Home Assistant erst bei Bedarf.

## Portal

### Anmeldung

Das Portal ist ein SAP-System, das Azure B2C als Anmeldedienst nutzt (SAML):

1. Portal aufrufen; es leitet mit `saml2idp=B2C-Minol-Tenant` zu Azure B2C weiter.
2. Aus der Anmeldeseite (`SETTINGS`) CSRF-Token und Transaktion lesen.
3. E-Mail und Passwort an `SelfAsserted` senden.
4. Über `confirmed` die SAML-Antwort abholen.
5. Die SAML-Antwort und die folgenden Formulare an das Portal senden, bis es das Cookie `MYSAPSSO2` setzt.

Dabei ist zu beachten:

- **Cookies nicht in Anführungszeichen setzen** (`quote_cookie=False`), sonst werden die Anmelde-Cookies verfälscht.
- **URLs nicht neu kodieren**, sonst kann der Parameter `SAMLRequest` ungültig werden.
- **Minol leitet auf URLs mit explizitem Port `:443` weiter.** Der Host-Vergleich berücksichtigt das.
- **Eigene HTTP-Sitzung pro Client**, denn jede Anmeldung löscht alle Cookies.

### Datenabruf

Pfad: `/minol.com~kundenportal~em~web/rest/EMData/`

| Endpunkt | Liefert |
|---|---|
| `getUserTenants` | Wohnungen des Kontos |
| `getLayerInfo` | Verfügbare Ansichten und Monate |
| `readData` | Monatswerte je Raum (`chart`) und Zähler (`table`) |

Pro Abruf gibt es einen `readData`-Aufruf je Verbrauchsart. Warmwasser wird zweimal abgefragt, in kWh und in m³ (`valuesInKWH`).

Dazu kommt je Verbrauchsart eine Anfrage für Minols Vergleichswerte:

| Verbrauchsart | `refObject` | Ansicht | Vergleich mit |
|---|---|---|---|
| Heizung | `DIN_AVG` | `100EH` oder `100KWH` | Normwert |
| Warmwasser (kWh) | `DIN_AVG` | `200` | Normwert |
| Kaltwasser | `UPPER_LEVEL` | `300` | Durchschnitt, vermutlich des Gebäudes |

Eine unverständliche Antwort darauf wird protokolliert, die Verbrauchswerte werden trotzdem aktualisiert.

Eine abgelaufene Sitzung meldet das Portal auch mit Status 200 und einer HTML-Seite. Der Client meldet sich dann einmal neu an, außer die Sitzung ist gerade erst entstanden.

Unerwartete Datentypen führen zu `MinolProtocolError`. Die Meldung nennt nie den Wert, weil er persönlich sein kann.

### Statuskennzeichen

| Wert | Bedeutung laut Portal |
|---|---|
| leer | Keine Besonderheit |
| `E` | Enthält rechnerische Ersatzwerte |
| `F` | Nicht alle Werte per Funk übermittelt oder durch Ersatzwerte simuliert |
| `B` | `E` und `F` |

Die Integration setzt bei jedem Kennzeichen das Attribut `provisional`.

## Home Assistant

### Sensoren

| Sensor | Gerät | Wert |
|---|---|---|
| Verbrauch letzter Monat, gesamt | „Minol“ | Je Verbrauchsart |
| Verbrauch letzter Monat, je Raum | Zähler des Raums | Warmwasser in kWh und m³ |
| Abweichung vom Vergleichswert | „Minol“ | Letzter Monat in %, negativ heißt weniger; unbekannt ohne Vergleich oder wenn ein Raum fehlt |
| Berichtsmonat | „Minol“ | Neuester Monat mit mindestens einem Wert, z. B. `2026-11` |
| Letzter Abruf | „Minol“ | Letzter erfolgreicher Abruf; bleibt bei Fehlern sichtbar |
| Zählerstand | Ein Gerät je Zähler | Letzter Stand; bei Heizkostenverteilern ohne Einheit |
| Bewertungsfaktor | Heizkostenverteiler | Gewichtet die Einheiten nach Heizkörper, in den kWh-Werten bereits enthalten |

Verbrauchs- und Vergleichssensoren haben diese Attribute:

| Attribut | Anzeige | Wert |
|---|---|---|
| `month` | Verbrauchsmonat | z. B. `2026-11` |
| `status` | Datenqualität | `complete`, `substitute` (`E`), `incomplete` (`F`) oder `substitute_and_incomplete` (`B`) |
| `provisional` | Vorläufig | `true`, sobald Minol ein Kennzeichen setzt |
| `reference` | Normwert oder Durchschnitt | Nur bei Vergleichssensoren |

Neue Räume und Zähler kommen automatisch hinzu.

Das Portal liefert Monatswerte je Raum, nicht je Zähler. Der Raumverbrauch gehört deshalb nur dann zum Zählergerät, wenn der Raum genau einen Zähler mit Werten hat. Sonst bleibt er unter „Minol“, außer es gibt nur diesen einen Raum: Dann entfällt er, weil er der Gesamtsumme entspricht.

**Die Verbrauchssensoren und Zählerstände haben absichtlich keine `state_class`.** Minol meldet Monate im Nachhinein, Home Assistant würde sie sonst am Tag des Abrufs verbuchen.

### Langzeitstatistik

| Statistik-ID | Einheit | Bereich im Energie-Dashboard |
|---|---|---|
| `minol:<Nutzernummer>_heating_energy` | kWh | Gas |
| `minol:<Nutzernummer>_hot_water_energy` | kWh | Gas |
| `minol:<Nutzernummer>_hot_water_volume` | m³ | Wasser |
| `minol:<Nutzernummer>_cold_water_volume` | m³ | Wasser |

Hat eine Verbrauchsart mehrere Räume, gibt es zusätzlich eine Statistik je Raum mit Werten, z. B. `minol:<Nutzernummer>_heating_energy_bad`. Sie ist für Diagramme gedacht. Als Quelle im Energie-Dashboard würde sie doppelt zählen, weil der Raum schon in der Summe steckt.

Jeder Monat wird auf den 1. um 0 Uhr deutscher Zeit gebucht, unabhängig von der Zeitzone in Home Assistant. Sonst würde ein Wechsel alle Monate verdoppeln. Bei jedem Abruf:

1. vorhandene Monate aus der Datenbank lesen
2. mit den Portalwerten überschreiben; fehlt in einer Summe ein Raum, der in anderen Monaten Werte hat, nur durch einen höheren Wert
3. alle Summen neu berechnen und speichern

So werden Korrekturen übernommen, und Monate, die das Portal nicht mehr anbietet, bleiben erhalten. Ein fehlender Wert wird nie als 0 gespeichert. Scheitert der Import, zeigen die Sensoren trotzdem neue Werte.

### Fehler

| Fehler | Ursache | Verhalten im Betrieb |
|---|---|---|
| `MinolAuthError` | Zugangsdaten abgelehnt | Fragt nach dem Passwort; keine Wiederholung, um eine Kontosperre zu vermeiden |
| `MinolConnectionError` | Netzwerk oder Server | Neuer Versuch beim nächsten Abruf |
| `MinolProtocolError` | Unerwartete Antwort, etwa nach einer Portaländerung | Neuer Versuch beim nächsten Abruf |

**Login-Sperre:** Scheitert schon die Einrichtung, versucht Home Assistant es alle paar Minuten erneut. Damit das keine Kontosperre auslöst, ruft die Integration nach einem Fehler vorerst nichts ab, sofern sie dabei das Passwort gesendet hat: 1 Stunde nach `MinolConnectionError`, 11 Stunden nach `MinolProtocolError`. Die Sperre gilt für alle Wohnungen des Kontos. Ein Neustart oder eine erfolgreiche Anmeldung im Einrichtungsdialog hebt sie auf.

### Benachrichtigungen

Monatsbericht, Korrekturen und Störungen lassen sich per Automation an Telegram schicken. Fertige Vorlagen stehen unter [Benachrichtigungen](benachrichtigungen.md). Sie verwenden die Sensoren „Berichtsmonat“, „Letzter Abruf“, Verbrauch und Abweichung sowie die Attribute `month` und `provisional`. Werden diese umbenannt, müssen die Vorlagen angepasst werden.

### Diagnose-Export

Er nennt Zustand, Art des Fehlers (ohne Text), angebotene Ansichten und Monate sowie je Monat, ob Werte vorliegen. Exportiert wird nur, was `diagnostics.py` ausdrücklich aufführt: keine Zugangsdaten, Namen, Nummern oder Messwerte.

## Sicherheit

- Anfragen gehen nur an `webservices.minol.com` und `minolauth.b2clogin.com`, auch nach Weiterleitungen.
- Fehlermeldungen enthalten keine URLs, weil darin Anmelde-Token stehen können.
- Home Assistant speichert das Passwort unverschlüsselt in seiner Konfiguration und damit auch in Backups.
- HAR-Dateien enthalten Passwörter und sind per `.gitignore` ausgeschlossen.

## Entwicklung

Voraussetzung: [uv](https://docs.astral.sh/uv/)

**Portal prüfen**

```powershell
uv run scripts/portal_check.py --no-login   # nur Anmeldeseite, ohne Zugangsdaten
uv run scripts/portal_check.py              # Anmeldung und Abruf
```

**Portaltests** (Windows oder Linux)

```powershell
uv run pytest
```

**Home-Assistant-Tests** (nur Linux oder WSL)

```bash
export UV_PROJECT_ENVIRONMENT=~/.cache/minol-ha-venv   # getrennt von der Windows-Umgebung
uv run --group ha pytest
```

Beide Testgruppen laufen getrennt, weil das Home-Assistant-Testpaket Netzwerkzugriffe sperrt. Stand heute bestehen 42 Portaltests und 47 Home-Assistant-Tests (mit 2026.10.4).

**Installieren:** `custom_components/minol` nach `/config/custom_components/minol` kopieren, Home Assistant neu starten und unter „Geräte & Dienste“ Minol hinzufügen. Benötigt Home Assistant ab 2026.10.

## Bekannte Grenzen

- **Nur Monatswerte**, feinere bietet das Portal nicht.
- **Keine offizielle Schnittstelle:** Änderungen am Portal können die Integration lahmlegen. Dann zuerst das Prüfskript ausführen.
- **Summen können unvollständig sein:** Fehlt der Wert eines Raums, zählt die Monatssumme nur die übrigen. Eine Korrektur nach unten kommt dann erst an, wenn der Monat vollständig ist.
- **Entfernte Zähler:** Hat ein Raum dauerhaft keine Werte mehr, bleibt der Vergleich unbekannt, bis das Portal auch seine alten Werte nicht mehr anbietet.
- **Gleichnamige Räume** werden zusammengezählt.

## Offen

- Lizenz sowie Dokumentations- und Issue-Link im Manifest, nötig für eine Veröffentlichung über HACS
- Automatische Prüfung mit hassfest und HACS
- Minol-App als zweite Datenquelle, falls nötig
