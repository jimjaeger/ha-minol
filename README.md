<img src="custom_components/minol/brand/icon.png" alt="Zähler mit Tropfen" width="96" align="right">

# Minol für Home Assistant

Holt deinen monatlichen Verbrauch von Heizung, Warm- und Kaltwasser aus dem [Minol-Kundenportal](https://webservices.minol.com) nach Home Assistant.

Dies ist ein privates Projekt ohne Verbindung zu Minol.

## Was du bekommst

- **Energie-Dashboard:** alle Monate, die Minol anbietet, auch rückwirkend
- **Verbrauch im letzten Monat:** für die Wohnung und je Raum
- **Historie je Raum:** für eigene Diagramme
- **Vergleich:** wie viel Prozent du über oder unter Minols Vergleichswert liegst
- **Zählerstände und Bewertungsfaktoren:** zum Prüfen der Abrechnung
- **Datenqualität:** zeigt, wenn Minol Werte nur berechnet statt gemessen hat
- **Benachrichtigungen:** [Vorlagen für Telegram](docs/benachrichtigungen.md)

Minol liefert **nur Monatswerte**. Tageswerte oder eine Leckage-Warnung sind damit nicht möglich.

## Voraussetzungen

- Home Assistant ab 2026.10
- Ein Konto im Minol-Kundenportal, in dem du deine Verbrauchswerte siehst

## Installation

1. Den Ordner `custom_components/minol` nach `/config/custom_components/minol` in Home Assistant kopieren.
2. Home Assistant neu starten.
3. Einstellungen → Geräte & Dienste → Integration hinzufügen → **Minol**.
4. E-Mail und Passwort des Minol-Kundenportals eingeben.

Danach fragt Home Assistant nach Räumen für die Geräte. Das ist freiwillig.

**Aktualisieren:** Ordner ersetzen und Home Assistant neu starten. Eine neue Einrichtung ist nicht nötig.

## Energie-Dashboard

Unter Einstellungen → Dashboards → Energie hinzufügen:

| Bereich | Auswahl („Minol …“) |
|---|---|
| Wasser | Kaltwasser, Warmwasser |
| Gas | Heizung, Warmwasser Energie |

- **Jahresansicht verwenden:** Jeder Monat ist auf den 1. gebucht, deshalb bleiben Tages- und Monatsansicht fast leer.
- **Keine einzelnen Räume hinzufügen:** Sie stecken schon in der Summe und würden doppelt zählen.

## Diagramm je Raum

Dashboard bearbeiten → Karte hinzufügen → Manuell:

```yaml
type: statistics-graph
title: Heizung je Raum
chart_type: bar-stack
period: month
days_to_show: 365
stat_types: [change]
entities:
  - entity: minol:NUTZERNUMMER_heating_energy_bad
    name: Bad
  - entity: minol:NUTZERNUMMER_heating_energy_wohnzimmer
    name: Wohnzimmer
```

Deine Statistiken findest du unter Entwicklerwerkzeuge → Statistik. Sie beginnen mit `minol:`.

## Wenn etwas nicht klappt

| Problem | Lösung |
|---|---|
| Anmeldung abgelehnt | Erst im Browser prüfen, bevor du es erneut versuchst, damit Minol dein Konto nicht sperrt |
| „Werte vorläufig“ | Minol hat Werte ersetzt oder nicht vollständig empfangen. Korrekturen werden automatisch übernommen |
| Keine neuen Werte | Sensor „Letzter Abruf“ ansehen. Ist er aktuell, hat Minol noch nichts Neues |
| „Paused until …“ | Nach einem Fehler wartet die Integration bis zu 11 Stunden, damit Minol dein Konto nicht sperrt. Ein Neustart von Home Assistant hebt die Pause auf |
| Anderer Fehler | Einstellungen → System → Protokolle nach `minol` durchsuchen. Bei der Integration gibt es außerdem einen Diagnose-Download ohne persönliche Daten |

Dein Passwort speichert Home Assistant unverschlüsselt in seiner Konfiguration, also auch in Backups.

## Weitere Dokumentation

- [Benachrichtigungen per Telegram](docs/benachrichtigungen.md)
- [Implementierung](docs/implementierung.md): Aufbau, Portal-Schnittstelle, Entwicklung und Tests
- [Analyse bestehender Projekte](docs/analyse-bestehende-projekte.md)
- [Plan für Version 0.2](docs/plan-0.2.md) (abgeschlossen)

Die Portal-Anmeldung entstand mit Hilfe der MIT-lizenzierten Projekte [ha-minol-verbrauchsanzeige](https://github.com/andyblenk/ha-minol-verbrauchsanzeige) und [minol](https://github.com/BastiOfBerlin/minol).
