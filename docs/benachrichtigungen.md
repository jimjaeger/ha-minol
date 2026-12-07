# Benachrichtigungen per Telegram

Stand: 7. Dezember 2026

Drei Automationen melden neue Minol-Werte, Korrekturen und Störungen. Sie gehören nicht zur Integration selbst, sondern werden in Home Assistant angelegt und nutzen deren Sensoren.

| Automation | Meldet sich |
|---|---|
| [Monatsbericht](#monatsbericht) | Sobald ein neuer Monat vorliegt |
| [Ersatzwerte korrigiert](#ersatzwerte-korrigiert) | Wenn Minol den letzten Monat nicht mehr als vorläufig kennzeichnet |
| [Störung](#störung) | Nach 3 Tagen ohne erfolgreichen Abruf, danach wöchentlich; außerdem am 20., falls der Vormonat noch fehlt |

Ein Monatsbericht sieht so aus (Beispielwerte):

> **Minol: Januar 2026**
> Heizung: 250,0 kWh (10 % unter Norm, vorläufig)
> Warmwasser: 1,50 m³ (5 % über Norm)
> ⚠️ Kaltwasser: 4,00 m³ (30 % über Durchschnitt)

⚠️ steht vor Werten, die mehr als 25 % über dem Vergleich liegen.

## Einrichten

Voraussetzung sind die Minol-Integration ab Version 0.2 und ein eingerichteter [Telegram-Bot](https://www.home-assistant.io/integrations/telegram_bot/).

1. **Helfer anlegen:** Einstellungen → Geräte & Dienste → Helfer → Helfer erstellen → Text, mit dem Namen `Minol zuletzt gemeldet`. Daraus wird `input_text.minol_zuletzt_gemeldet`.
2. **Automationen anlegen:** Einstellungen → Automationen → Automation erstellen → Neue Automation → Drei-Punkte-Menü → „In YAML bearbeiten“. Jede der drei einzeln einfügen.
3. **Anpassen:**
   - `DEINE_CHAT_ID` durch die eigene Chat-ID ersetzen.
   - Den Link auf das eigene Dashboard ändern. Ohne externe Adresse funktioniert er nur im Heimnetz.
   - Die Entitäts-IDs prüfen. Die hier genannten entstehen bei deutscher Spracheinstellung und einer Wohnung.
4. **Testen:** beim Monatsbericht im Drei-Punkte-Menü „Aktionen ausführen“ wählen. Das schickt den aktuellen Monat und trägt ihn im Helfer ein.

## Monatsbericht

Der Helfer speichert den zuletzt gemeldeten Monat. So kommt nach einem Neustart nichts doppelt, und der tägliche Auslöser um 18 Uhr holt Verpasstes nach. Der Monat wird erst nach erfolgreichem Versand eingetragen.

```yaml
alias: 'Minol: Monatsbericht'
description: Schickt neue Minol-Monatswerte per Telegram. Der Helfer merkt sich den zuletzt gemeldeten Monat. Der tägliche Auslöser holt Verpasstes nach.
triggers:
  - trigger: state
    entity_id:
      - sensor.minol_berichtsmonat
    for:
      minutes: 5
  - trigger: time
    at: '18:00:00'
conditions:
  - condition: template
    value_template: |-
      {% set neu = states('sensor.minol_berichtsmonat') %}
      {% set alt = states('input_text.minol_zuletzt_gemeldet') %}
      {{ neu is match('^[0-9]{4}-[0-9]{2}$') and (alt is not match('^[0-9]{4}-[0-9]{2}$') or neu > alt) }}
actions:
  - action: telegram_bot.send_message
    data:
      chat_id: DEINE_CHAT_ID
      title: |-
        {%- set monate = ['Januar','Februar','März','April','Mai','Juni','Juli','August','September','Oktober','November','Dezember'] -%}{%- set m = states('sensor.minol_berichtsmonat') -%}
        Minol: {{ monate[m[5:] | int(1) - 1] }} {{ m[:4] }}
      message: |-
        {%- set m = states('sensor.minol_berichtsmonat') -%}
        {%- set zeilen = [
          ('Heizung', 'sensor.minol_heizung_letzter_monat', 'kWh', '%.1f', 'sensor.minol_heizung_gegenuber_normwert', 'Norm'),
          ('Warmwasser', 'sensor.minol_warmwasser_letzter_monat', 'm³', '%.2f', 'sensor.minol_warmwasser_gegenuber_normwert', 'Norm'),
          ('Kaltwasser', 'sensor.minol_kaltwasser_letzter_monat', 'm³', '%.2f', 'sensor.minol_kaltwasser_gegenuber_durchschnitt', 'Durchschnitt')] -%}
        {%- for name, sensor, einheit, fmt, vergleich, bezug in zeilen -%}
        {%- if state_attr(sensor, 'month') == m and is_number(states(sensor)) -%}
        {%- set info = namespace(teile=[]) -%}
        {%- set abw = states(vergleich) | float(0) | round(0) | int -%}
        {%- set hat_vergleich = is_number(states(vergleich)) and state_attr(vergleich, 'month') == m -%}
        {%- if hat_vergleich and abw == 0 -%}{%- set info.teile = ['wie ' ~ bezug] -%}
        {%- elif hat_vergleich -%}{%- set info.teile = [(abw | abs) ~ ' % ' ~ ('über ' if abw > 0 else 'unter ') ~ bezug] -%}{%- endif -%}
        {%- if state_attr(sensor, 'provisional') -%}{%- set info.teile = info.teile + ['vorläufig'] -%}{%- endif -%}
        {{ '⚠️ ' if hat_vergleich and abw > 25 else '' }}{{ name }}: {{ (fmt | format(states(sensor) | float)) | replace('.', ',') }} {{ einheit }}{{ ' (' ~ info.teile | join(', ') ~ ')' if info.teile else '' }}
        {% else -%}
        {{ name }}: noch keine Werte
        {% endif -%}
        {%- endfor %}
        http://homeassistant.local:8123/DEIN_DASHBOARD
      parse_mode: plain_text
      disable_web_page_preview: true
  - action: input_text.set_value
    target:
      entity_id: input_text.minol_zuletzt_gemeldet
    data:
      value: '{{ states(''sensor.minol_berichtsmonat'') }}'
mode: single
```

## Ersatzwerte korrigiert

```yaml
alias: 'Minol: Ersatzwerte korrigiert'
description: Meldet per Telegram, wenn Minol die Kennzeichnung als vorläufig für den letzten Monat aufhebt.
triggers:
  - trigger: state
    entity_id:
      - sensor.minol_heizung_letzter_monat
      - sensor.minol_warmwasser_letzter_monat
      - sensor.minol_kaltwasser_letzter_monat
    attribute: provisional
    from: true
    to: false
conditions:
  - condition: template
    value_template: '{{ trigger.from_state.attributes.get(''month'') == trigger.to_state.attributes.get(''month'') }}'
actions:
  - action: telegram_bot.send_message
    data:
      chat_id: DEINE_CHAT_ID
      title: 'Minol: Werte nicht mehr vorläufig'
      message: |-
        {{ trigger.to_state.name | replace('Minol ', '') | replace(' letzter Monat', '') }} {{ trigger.to_state.attributes.month }}: jetzt {{ trigger.to_state.state | replace('.', ',') }} {{ trigger.to_state.attributes.unit_of_measurement }}, vorher {{ trigger.from_state.state | replace('.', ',') }}
        http://homeassistant.local:8123/DEIN_DASHBOARD
      parse_mode: plain_text
      disable_web_page_preview: true
mode: queued
max: 5
```

## Störung

```yaml
alias: 'Minol: Störung'
description: Meldet per Telegram, wenn Minol 3 Tage nicht abgerufen werden konnte (danach wöchentlich) oder am 20. der Vormonat noch fehlt.
triggers:
  - trigger: time
    at: '18:00:00'
variables:
  problem: |-
    {%- set abruf = states('sensor.minol_letzter_abruf') | as_datetime(none) -%}
    {%- set seit = abruf if abruf is not none else (states.sensor.minol_letzter_abruf.last_changed if states.sensor.minol_letzter_abruf is not none else now()) -%}
    {%- set tage = ((now() - seit).total_seconds() / 86400) | int -%}
    {%- set vormonat = (now().replace(day=1) - timedelta(days=1)).strftime('%Y-%m') -%}
    {%- set stand = states('sensor.minol_berichtsmonat') -%}
    {%- if tage == 3 or (tage > 3 and tage % 7 == 0) -%}
    Seit {{ tage }} Tagen kein erfolgreicher Abruf. Bitte die Minol-Integration prüfen.
    {%- elif now().day == 20 and stand is match('^[0-9]{4}-[0-9]{2}$') and stand < vormonat -%}
    Für {{ vormonat }} gibt es noch keine Werte, der letzte Stand ist {{ stand }}.
    {%- endif -%}
conditions:
  - condition: template
    value_template: '{{ problem | trim != '''' }}'
actions:
  - action: telegram_bot.send_message
    data:
      chat_id: DEINE_CHAT_ID
      title: 'Minol: Störung'
      message: '{{ problem }}'
      parse_mode: plain_text
      disable_web_page_preview: true
mode: single
```

## Grenzen

- **Verzögerung:** Die Integration fragt Minol alle 12 Stunden ab. Der Bericht kommt also bis zu einem halben Tag nach den Werten.
- **Verpasste Korrekturen:** Korrigiert Minol einen Monat erst, wenn schon der nächste vorliegt, oder während Home Assistant neu startet, kommt keine Nachricht. Die Historie wird trotzdem berichtigt.
- **Warmwasser:** Der Bericht zeigt m³, die Abweichung vergleicht die Energie in kWh.

## Teststand

Der Monatsbericht wurde auf Home Assistant 2026.12.0 vollständig ausgeführt. Bei „Störung“ sind Texte und Regeln getestet, „Ersatzwerte korrigiert“ wurde noch nicht ausgelöst.
