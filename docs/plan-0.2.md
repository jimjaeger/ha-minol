# Plan for version 0.2

As of 7 December 2026. Status: implemented and installed. Only the diagnostics download has not been tried on the real system yet.

## Goal

| No. | Feature | Result in Home Assistant |
|---|---|---|
| 1 | Comparison value | 3 sensors: deviation in % for heating, hot water and cold water |
| 2 | Freshness | 2 diagnostic sensors: report month and last fetch |
| 3 | Diagnostics download | Download under "Devices & services", without personal data |

Existing sensors, statistics and the energy dashboard remain unchanged.

## Order

1. **Commit version 0.1**, so that there is a way back.
2. Implement **freshness**. The diagnostics download uses the time of the last fetch.
3. Implement the **diagnostics download**. It helps if step 4 causes problems.
4. Implement the **comparison value** and test it on the real account with the check script.
5. **Completion:** version 0.2.0, all tests, documentation, installation.

## 1. Comparison value

**Display:** e.g. "Heating compared to standard: −20 %". Negative means less consumption. The calculation uses the last month:

`(own consumption / comparison value − 1) × 100`

**The comparison is not the same everywhere**, so the names differ:

| Kind | Request (`refObject`, view) | Compared with | Sensor name |
|---|---|---|---|
| Heating | `DIN_AVG`, `100EH` | Standard value | Heating compared to standard |
| Hot water (kWh) | `DIN_AVG`, `200` | Standard value | Hot water compared to standard |
| Cold water | `UPPER_LEVEL`, `300` | Average, presumably of the building | Cold water compared to average |

In our recording, the standard value for heating follows a fixed distribution over the year (November 12 %, October 8 %, June to August 1.3 % each). The actual weather apparently plays no part: in a cold month it is easier to be above it.

**Implementation**

- `portal/client.py`: one more `readData` call per kind, using the view without rooms. So far, `NOREF` is requested and `REF` is discarded.
- `models.py`: comparison values per month in `Consumption`.
- `sensor.py`: three sensors with the attributes `month`, `reference` (comparison value) and `provisional`.

**Special cases**

- The comparison value or own value is missing, or the comparison value is 0: the sensor shows "unknown".
- The view is not offered: no sensor.
- Unexpected answer to the comparison request: update the consumption values anyway and log the problem.

**Done when** the comparison values in the check script match the portal.

## 2. Freshness

| Sensor | Value | Example |
|---|---|---|
| Report month | Latest month with at least one value | `2026-11` |
| Last fetch | Time of the last successful fetch | 3 hours ago |

**Implementation:** The time is stored in `coordinator.py`, the sensors go into `sensor.py`. "Last fetch" stays visible even if a fetch fails, because that is when it is needed.

**Possible automation** (adapt entity ID and notification service):

```yaml
triggers:
  - trigger: state
    entity_id: sensor.minol_report_month
    not_from: ["unknown", "unavailable"]
    not_to: ["unknown", "unavailable"]
actions:
  - action: notify.notify
    data:
      message: "New Minol values for {{ trigger.to_state.state }}"
```

If Minol later replaces a substitute with a measured value, the report month does not change and no message is sent.

**Done when** a new month changes the report month and a failed fetch does not change the time.

## 3. Diagnostics download

New file `diagnostics.py`. Only what is explicitly listed is exported, so new fields cannot slip out by accident.

| Included | Not included |
|---|---|
| Time of the last fetch, last error | E-mail, password, cookies |
| Views and months offered by the portal | User number, address, name of the entry |
| Per kind: unit, number of rooms and meters | Room names, meter numbers |
| Per month: value present yes/no, status flag | Consumption values, meter readings |

The download must also work if the setup failed.

**Done when** a test proves that none of the excluded data appears in the download.

## Tests

- **Portal:** read comparison values, missing view, unexpected answer
- **Home Assistant:** calculation, missing comparison value and comparison value 0, new month, failed fetch, download with and without the integration loaded
- **The existing 35 tests** must still pass

## Installation

Replace the folder `custom_components/minol` and restart Home Assistant. There is no need to set it up again.

## Not in 0.2

Publishing via HACS, costs, and monthly values per meter.
