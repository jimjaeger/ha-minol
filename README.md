<img src="custom_components/minol/brand/icon.png" alt="Meter with a drop" width="96" align="right">

# Minol for Home Assistant

Brings your monthly heating, hot water and cold water consumption from the [Minol customer portal](https://webservices.minol.com) to Home Assistant.

This is a private project and not affiliated with Minol.

## What you get

- **Energy dashboard:** all months Minol offers, including past ones
- **Consumption last month:** for the flat and per room
- **History per room:** for your own charts
- **Comparison:** how many percent you are above or below Minol's comparison value
- **Share of the property:** your part of the whole building's consumption last month
- **Meter readings and evaluation factors:** for checking your bill
- **Data quality:** shows when Minol calculated values instead of measuring them
- **Notifications:** [templates for Telegram](docs/notifications.md)

Minol provides **monthly values only**. Daily values or leak warnings are not possible with them.

## Supported meters

Everything the [Minol customer portal](https://webservices.minol.com) shows for your flat:

- **Heat cost allocators:** consumption in units or kWh, reading and evaluation factor. The factor sensors are disabled by default; enable them if you want to check your bill.
- **Hot water meters:** volume, and energy if Minol calculates it.
- **Cold water meters:** volume.

Not supported: other Minol services, e.g. smoke detectors.

## Requirements

- Home Assistant 2026.10 or later
- An account for the Minol customer portal that shows your consumption

## Installation

**With the Marketplace (Home Assistant 2026.11 or later):**

1. Settings → Marketplace → **Add from link** (top right): enter `https://github.com/jimjaeger/ha-minol` and select **Add**. Choose the type "Integration" if asked, and connect GitHub if prompted.
2. Open **Minol** in the list and select **Install**.
3. Restart Home Assistant if it asks you to.

**With [HACS](https://hacs.xyz) (Home Assistant 2026.10):**

1. HACS → three-dot menu → Custom repositories: add `https://github.com/jimjaeger/ha-minol` with the type "Integration".
2. Search for **Minol** in HACS and download it.
3. Restart Home Assistant.

**Manually:** Copy the folder `custom_components/minol` to `/config/custom_components/minol` and restart Home Assistant.

**Then set it up:**

1. Settings → Devices & services → Add integration → **Minol**.
2. Enter the e-mail address and password of your Minol customer portal account.
3. If the account has several flats, select one. Add the others the same way.

Home Assistant then asks for the areas of the devices. This is optional.

**Updating:** Update in the Marketplace (or HACS on Home Assistant 2026.10) or replace the folder, then restart Home Assistant. There is no need to set it up again.

**Changing the login:** Settings → Devices & services → Minol → three-dot menu → Reconfigure. A changed password is also asked for automatically.

## Energy dashboard

Add these under Settings → Dashboards → Energy:

| Section | Choose ("Minol …") |
|---|---|
| Water | Cold water, Hot water |
| Gas | Heating, Hot water energy |

- **Use the year view:** Each month is booked on the 1st, so the day and month views stay almost empty.
- **Do not add single rooms:** They are already part of the total and would count twice.

## Chart per room

Edit dashboard → Add card → Manual:

```yaml
type: statistics-graph
title: Heating per room
chart_type: bar-stack
period: month
days_to_show: 365
stat_types: [change]
entities:
  - entity: minol:USER_NUMBER_heating_energy_bad
    name: Bathroom
  - entity: minol:USER_NUMBER_heating_energy_wohnzimmer
    name: Living room
```

For the share of the property, use `stat_types: [mean]`, `chart_type: bar` and the statistic `minol:USER_NUMBER_heating_share`, `…_hot_water_share` or `…_cold_water_share`. The portal only offers the latest month, so the history starts when you install version 0.5.0.

The IDs of rooms end with the room names used by Minol. You can find your statistics under Developer tools → Statistics. They start with `minol:`.

## Troubleshooting

| Problem | Solution |
|---|---|
| Login rejected | Check the login in a browser before you try again, so that Minol does not lock your account |
| Values are "provisional" | Minol replaced values or did not receive all of them. Corrections are applied automatically |
| No new values | Look at the sensor "Last fetch". If it is recent, Minol has nothing new yet |
| "Paused until …" | After an error the integration waits up to 11 hours, so that Minol does not lock your account. Settings → Repairs shows the pause. Restarting Home Assistant ends it |
| A meter was replaced | The new meter gets a device of its own. Delete the old device on its page (three-dot menu) |
| Any other error | Search for `minol` under Settings → System → Logs. The integration also offers a diagnostics download without personal data |

Home Assistant stores your password unencrypted in its configuration, and therefore also in backups.

## Removal

1. Settings → Devices & services → Minol → three-dot menu → Delete.
2. Remove Minol in the Marketplace (or HACS on Home Assistant 2026.10), or delete the folder `custom_components/minol`. Then restart Home Assistant.

The monthly statistics (`minol:…`, see Developer tools → Statistics) stay in the database. They are kept if you set Minol up again later.

## More documentation

- [Notifications via Telegram](docs/notifications.md)
- [Implementation](docs/implementation.md): structure, portal interface, development and tests
- [Analysis of existing projects](docs/existing-projects.md)

## License

[MIT](LICENSE)

The portal login was worked out with the help of the MIT-licensed projects [ha-minol-verbrauchsanzeige](https://github.com/andyblenk/ha-minol-verbrauchsanzeige) and [minol](https://github.com/BastiOfBerlin/minol).
