# Analyse bestehender Minol-Projekte

Stand: 7. Dezember 2026

## Ergebnis

Es gibt zwei native Home-Assistant-Integrationen, zwei MQTT-Add-ons und eine Python-Bibliothek für Minol. Keine davon verbindet nach unserer Prüfung beides:

- automatische Anmeldung mit E-Mail und Passwort
- Import der Monatshistorie als Langzeitstatistik für das Energie-Dashboard

Diese Lücke rechtfertigt eine eigene Integration. Wer nur Sensoren pro Zähler braucht, ist mit [ha-minol-verbrauchsanzeige](https://github.com/andyblenk/ha-minol-verbrauchsanzeige) bereits bedient.

## Grundlage der Analyse

Gesucht wurde auf GitHub (Repositories und Code), im HACS-Katalog und im Web. Ausgewertet wurden READMEs, Dateilisten, Issue-Titel und bei einigen Projekten Teile des Codes. **Kein Projekt wurde installiert oder ausgeführt.** Angaben zu Funktionen stammen daher überwiegend aus der jeweiligen Dokumentation.

## Überblick

| Projekt | Art | Zugang | Historie im Energie-Dashboard | Lizenz | Letzter Push | Sterne |
|---|---|---|---|---|---|---|
| [andyblenk/ha-minol-verbrauchsanzeige](https://github.com/andyblenk/ha-minol-verbrauchsanzeige) | Integration, im HACS-Katalog | Webportal | Kein Import gefunden | MIT | 20.11.2026 | 3 |
| [Asdoos/Minol](https://github.com/Asdoos/Minol) | Integration, HACS Custom Repository | API der Minol-App | Ja | MIT laut README, keine Lizenzdatei | 14.11.2026 | 0 |
| [Gr4ph1xZ/Minol-MQTT-Bridge](https://github.com/Gr4ph1xZ/Minol-MQTT-Bridge) | Add-on mit MQTT | Webportal über Playwright | Nein, Historie nur als Attribut | MIT | 10.05.2026 | 14 |
| [23Phantom08/ha_addons](https://github.com/23Phantom08/ha_addons) | Add-on mit MQTT | Webportal über Playwright | Nicht dokumentiert | MIT | 15.03.2026 | 2 |
| [BastiOfBerlin/minol](https://github.com/BastiOfBerlin/minol) | Python-Bibliothek und CLI | Webportal | Entfällt | MIT | 18.03.2026 | 0 |

## Die Projekte im Einzelnen

### andyblenk/ha-minol-verbrauchsanzeige

Integration `minol_portal`, Version 0.3.6, ab Home Assistant 2026.9.4.

**Stärken**

- Anmeldung ohne Browser (SAML über Azure B2C), ohne zusätzliche Python-Pakete
- Meldet sich nach Ablauf der Sitzung selbst neu an
- Ein Gerät pro Zähler, mehrere Wohnungen möglich
- Speichert Monatswerte dauerhaft und übernimmt nachträgliche Korrekturen

**Schwächen**

- Im geprüften Code (`sensor.py`, `history.py`, `coordinator.py`) kein Import von Langzeitstatistiken. Vergangene Monate erscheinen damit nicht rückwirkend im Energie-Dashboard.
- Keine Tests im Repository
- Bei mehreren Wohnungen muss die Nutzereinheiten-ID von Hand eingegeben werden

**Für uns:** beste Vorlage für Anmeldung und Datenabruf.

### Asdoos/Minol

Integration `minol_energy`, Version 0.9.0.

**Stärken**

- Importiert alle Monate seit Einzug als Langzeitstatistik
- Zusätzlich CO₂- und Kostensensoren
- Tests und Diagnose-Export vorhanden

**Schwächen**

- Bei der Einrichtung muss der Nutzer eine URL aus dem Browser kopieren
- Das Refresh-Token gilt 14 Tage; ist Home Assistant länger aus, ist eine neue Anmeldung nötig
- Verwendet im Code hinterlegte Zugangsdaten der Minol-App
- Minol hat den früheren Anmeldeweg im November 2026 abgeschaltet
- Nur eine Einrichtung pro Home-Assistant-Instanz (`single_config_entry`)

**Für uns:** Vorbild für den Statistik-Import. Ohne Lizenzdatei übernehmen wir keinen Code.

### Gr4ph1xZ/Minol-MQTT-Bridge

**Stärken**

- Sensoren entstehen automatisch über MQTT Discovery
- Werte je Raum und Vergleich mit dem DIN-Durchschnitt

**Schwächen**

- Benötigt Playwright samt Browser und einen MQTT-Broker
- Offene Issues zu Einheiten ([#3](https://github.com/Gr4ph1xZ/Minol-MQTT-Bridge/issues/3)), `state_class` ([#11](https://github.com/Gr4ph1xZ/Minol-MQTT-Bridge/issues/11)) und negativen Monatswerten ([#13](https://github.com/Gr4ph1xZ/Minol-MQTT-Bridge/issues/13))

**Für uns:** Die Issues zeigen, welche Fehler zu vermeiden sind.

### 23Phantom08/ha_addons

Add-on-Sammlung mit einem Minol-Add-on.

**Stärken**

- Sensoren für aktuelle und letzte Abrechnungsperiode

**Schwächen**

- Playwright, laut README mindestens 512 MB RAM, dazu ein MQTT-Broker
- Rechnet Warmwasser mit dem festen Faktor 58,15 um
- Blendet Nullwerte aus, obwohl 0 etwa bei der Heizung im Sommer ein gültiger Wert ist

**Für uns:** keine Vorlage.

### BastiOfBerlin/minol

Asynchrone Bibliothek auf Basis von `aiohttp`, auch auf PyPI. Hauptrepository laut README auf [Codeberg](https://codeberg.org/BastiOfBerlin/minol).

**Stärken**

- Anmeldung Schritt für Schritt dokumentiert ([DEVELOPMENT.md](https://github.com/BastiOfBerlin/minol/blob/HEAD/DEVELOPMENT.md))
- Tests vorhanden

**Schwächen**

- Keine Home-Assistant-Anbindung
- Die Nutzernummer muss angegeben werden

**Für uns:** Referenz für Anmeldung und Fehlersuche.

### Nicht weiter betrachtet

- [HaMaKac/MinolZennerScraper](https://github.com/HaMaKac/MinolZennerScraper): Selenium-Skript von 2022, ohne Home-Assistant-Bezug
- [BrfSkagagard/collect-data-from-minol](https://github.com/BrfSkagagard/collect-data-from-minol): letzte Aktualisierung 2016

## Folgerungen für unsere Integration

| Entscheidung | Begründung |
|---|---|
| Native Integration statt Add-on | Kein Browser und kein MQTT-Broker nötig |
| Webportal statt App-API | Anmeldung mit E-Mail und Passwort, keine fremden App-Zugangsdaten |
| Langzeitstatistiken importieren | Schließt die Lücke; Vergangenheit erscheint unter dem richtigen Monat |
| Kein `total_increasing` für Monatswerte | Asdoos verlor damit nach eigenen Angaben 43 bis 53 % des Verbrauchs |
| Korrekturen ab dem betroffenen Monat neu berechnen | Das Portal kennzeichnet manche Werte, vermutlich als geschätzt |
| Fehlende Werte nicht als 0 speichern | 0 ist ein gültiger Verbrauch |
| Geräte über die Gerätenummer führen | Räume können mehrere Zähler haben, Zähler werden getauscht |

## Risiken

- **Keine offizielle Schnittstelle:** Minol kann Anmeldung oder Datenformat jederzeit ändern. Das gilt für alle genannten Projekte.
- **Monatswerte:** Das Portal bietet in unserer Aufzeichnung nur Monat, Quartal und Jahr. Tageswerte sind darüber nicht möglich.
- **Lizenz:** Bei übernommenem MIT-Code muss der Urheberhinweis erhalten bleiben.
