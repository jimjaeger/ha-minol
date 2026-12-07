# Notifications via Telegram

As of 7 December 2026

Three automations report new Minol values, corrections and problems. They are not part of the integration. You create them in Home Assistant, and they use the integration's sensors.

| Automation | Sends a message |
|---|---|
| [Monthly report](#monthly-report) | As soon as a new month is available |
| [Substitutes corrected](#substitutes-corrected) | When Minol no longer marks the last month as provisional |
| [Problem](#problem) | After 3 days without a successful fetch, then weekly; also on the 20th if the previous month is still missing |

A monthly report looks like this (example values):

> **Minol: January 2026**
> Heating: 250.0 kWh (10 % below standard, provisional)
> Hot water: 1.50 m³ (5 % above standard)
> ⚠️ Cold water: 4.00 m³ (30 % above average)

⚠️ marks values that are more than 25 % above the comparison value.

## Setup

You need version 0.2 or later of the Minol integration and a configured [Telegram bot](https://www.home-assistant.io/integrations/telegram_bot/).

1. **Create a helper:** Settings → Devices & services → Helpers → Create helper → Text, with the name `Minol last reported`. This becomes `input_text.minol_last_reported`.
2. **Create the automations:** Settings → Automations → Create automation → Create new automation → three-dot menu → "Edit in YAML". Paste each of the three separately.
3. **Adapt them:**
   - Replace `YOUR_CHAT_ID` with your own chat ID.
   - Change the link to your own dashboard. Without an external address it only works in your home network.
   - Check the entity IDs. Those used here result from English as the language and a single flat. For German, see [below](#entity-ids-in-german).
4. **Test:** Choose "Run actions" in the three-dot menu of the monthly report. This sends the current month and stores it in the helper.

### Entity IDs in German

If Home Assistant was set to German when you added Minol, replace these IDs:

| English | German |
|---|---|
| `sensor.minol_report_month` | `sensor.minol_berichtsmonat` |
| `sensor.minol_last_fetch` | `sensor.minol_letzter_abruf` |
| `sensor.minol_heating_last_month` | `sensor.minol_heizung_letzter_monat` |
| `sensor.minol_hot_water_last_month` | `sensor.minol_warmwasser_letzter_monat` |
| `sensor.minol_cold_water_last_month` | `sensor.minol_kaltwasser_letzter_monat` |
| `sensor.minol_heating_compared_to_standard` | `sensor.minol_heizung_gegenuber_normwert` |
| `sensor.minol_hot_water_compared_to_standard` | `sensor.minol_warmwasser_gegenuber_normwert` |
| `sensor.minol_cold_water_compared_to_average` | `sensor.minol_kaltwasser_gegenuber_durchschnitt` |

In "Substitutes corrected", also replace `' last month'` with `' letzter Monat'`.

## Monthly report

The helper stores the month that was reported last. This prevents duplicates after a restart, and the daily trigger at 18:00 catches up on anything missed. The month is only stored after the message was sent successfully.

```yaml
alias: 'Minol: Monthly report'
description: Sends new monthly Minol values via Telegram. The helper remembers the month reported last. The daily trigger catches up on anything missed.
triggers:
  - trigger: state
    entity_id:
      - sensor.minol_report_month
    for:
      minutes: 5
  - trigger: time
    at: '18:00:00'
conditions:
  - condition: template
    value_template: |-
      {% set new = states('sensor.minol_report_month') %}
      {% set old = states('input_text.minol_last_reported') %}
      {{ new is match('^[0-9]{4}-[0-9]{2}$') and (old is not match('^[0-9]{4}-[0-9]{2}$') or new > old) }}
actions:
  - action: telegram_bot.send_message
    data:
      chat_id: YOUR_CHAT_ID
      title: |-
        {%- set months = ['January','February','March','April','May','June','July','August','September','October','November','December'] -%}{%- set m = states('sensor.minol_report_month') -%}
        Minol: {{ months[m[5:] | int(1) - 1] }} {{ m[:4] }}
      message: |-
        {%- set m = states('sensor.minol_report_month') -%}
        {%- set rows = [
          ('Heating', 'sensor.minol_heating_last_month', 'kWh', '%.1f', 'sensor.minol_heating_compared_to_standard', 'standard'),
          ('Hot water', 'sensor.minol_hot_water_last_month', 'm³', '%.2f', 'sensor.minol_hot_water_compared_to_standard', 'standard'),
          ('Cold water', 'sensor.minol_cold_water_last_month', 'm³', '%.2f', 'sensor.minol_cold_water_compared_to_average', 'average')] -%}
        {%- for name, sensor, unit, fmt, comparison, reference in rows -%}
        {%- if state_attr(sensor, 'month') == m and is_number(states(sensor)) -%}
        {%- set info = namespace(parts=[]) -%}
        {%- set deviation = states(comparison) | float(0) | round(0) | int -%}
        {%- set has_comparison = is_number(states(comparison)) and state_attr(comparison, 'month') == m -%}
        {%- if has_comparison and deviation == 0 -%}{%- set info.parts = ['same as ' ~ reference] -%}
        {%- elif has_comparison -%}{%- set info.parts = [(deviation | abs) ~ ' % ' ~ ('above ' if deviation > 0 else 'below ') ~ reference] -%}{%- endif -%}
        {%- if state_attr(sensor, 'provisional') -%}{%- set info.parts = info.parts + ['provisional'] -%}{%- endif -%}
        {{ '⚠️ ' if has_comparison and deviation > 25 else '' }}{{ name }}: {{ fmt | format(states(sensor) | float) }} {{ unit }}{{ ' (' ~ info.parts | join(', ') ~ ')' if info.parts else '' }}
        {% else -%}
        {{ name }}: no values yet
        {% endif -%}
        {%- endfor %}
        http://homeassistant.local:8123/YOUR_DASHBOARD
      parse_mode: plain_text
      disable_web_page_preview: true
  - action: input_text.set_value
    target:
      entity_id: input_text.minol_last_reported
    data:
      value: '{{ states(''sensor.minol_report_month'') }}'
mode: single
```

## Substitutes corrected

```yaml
alias: 'Minol: Substitutes corrected'
description: Sends a message via Telegram when Minol no longer marks the last month as provisional.
triggers:
  - trigger: state
    entity_id:
      - sensor.minol_heating_last_month
      - sensor.minol_hot_water_last_month
      - sensor.minol_cold_water_last_month
    attribute: provisional
    from: true
    to: false
conditions:
  - condition: template
    value_template: '{{ trigger.from_state.attributes.get(''month'') == trigger.to_state.attributes.get(''month'') }}'
actions:
  - action: telegram_bot.send_message
    data:
      chat_id: YOUR_CHAT_ID
      title: 'Minol: Values no longer provisional'
      message: |-
        {{ trigger.to_state.name | replace('Minol ', '') | replace(' last month', '') }} {{ trigger.to_state.attributes.month }}: now {{ trigger.to_state.state }} {{ trigger.to_state.attributes.unit_of_measurement }}, previously {{ trigger.from_state.state }}
        http://homeassistant.local:8123/YOUR_DASHBOARD
      parse_mode: plain_text
      disable_web_page_preview: true
mode: queued
max: 5
```

## Problem

```yaml
alias: 'Minol: Problem'
description: Sends a message via Telegram when Minol could not be fetched for 3 days (then weekly), or when the previous month is still missing on the 20th.
triggers:
  - trigger: time
    at: '18:00:00'
variables:
  problem: |-
    {%- set fetch = states('sensor.minol_last_fetch') | as_datetime(none) -%}
    {%- set since = fetch if fetch is not none else (states.sensor.minol_last_fetch.last_changed if states.sensor.minol_last_fetch is not none else now()) -%}
    {%- set days = ((now() - since).total_seconds() / 86400) | int -%}
    {%- set previous_month = (now().replace(day=1) - timedelta(days=1)).strftime('%Y-%m') -%}
    {%- set latest = states('sensor.minol_report_month') -%}
    {%- if days == 3 or (days > 3 and days % 7 == 0) -%}
    No successful fetch for {{ days }} days. Please check the Minol integration.
    {%- elif now().day == 20 and latest is match('^[0-9]{4}-[0-9]{2}$') and latest < previous_month -%}
    There are no values for {{ previous_month }} yet, the latest month is {{ latest }}.
    {%- endif -%}
conditions:
  - condition: template
    value_template: '{{ problem | trim != '''' }}'
actions:
  - action: telegram_bot.send_message
    data:
      chat_id: YOUR_CHAT_ID
      title: 'Minol: Problem'
      message: '{{ problem }}'
      parse_mode: plain_text
      disable_web_page_preview: true
mode: single
```

## Limitations

- **Delay:** The integration queries Minol every 12 hours, so the report arrives up to half a day after the values.
- **Missed corrections:** If Minol corrects a month when the next one is already available, or while Home Assistant restarts, no message is sent. The history is corrected anyway.
- **Hot water:** The report shows m³, the deviation compares the energy in kWh.

## Test status

These English templates were translated from a German version and have not been run yet. Of the German version, the monthly report was run completely on Home Assistant 2026.12.0, the texts and rules of "Problem" were tested, and "Substitutes corrected" has not been triggered yet.
