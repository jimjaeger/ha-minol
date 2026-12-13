# Implementation of the Minol integration

As of 7 December 2026, version 0.5.0

The integration reads monthly values for heating, hot water and cold water from the Minol customer portal. It turns them into sensors and imports the history for the energy dashboard. Version 0.4.1 ran on Home Assistant 2026.12.1 with a real Minol account.

The [analysis of existing projects](existing-projects.md) explains why this integration exists.

## Structure

```mermaid
flowchart LR
    P[Minol portal] --> C[portal/<br>login and retrieval]
    C --> M[models.py<br>data model]
    M --> K[coordinator.py<br>every 12 hours]
    K --> S[sensor.py<br>sensors]
    K --> T[statistics.py<br>long-term statistics]
    T --> E[Energy dashboard]
```

Everything is in `custom_components/minol/`:

| File | Purpose |
|---|---|
| `portal/http.py` | HTTP access, only to the portal and the login service |
| `portal/auth.py` | Login |
| `portal/client.py` | Retrieves and converts consumption data |
| `models.py` | Data model, independent of the source |
| `errors.py` | Error classes |
| `coordinator.py` | Regular fetching |
| `sensor.py` | Sensors and devices |
| `units.py` | Minol's units in Home Assistant |
| `statistics.py` | Import of the monthly history |
| `diagnostics.py` | Diagnostics download |
| `config_flow.py` | Setup and renewed login |
| `translations/` | Texts in German and English |
| `icons.json` | Icons of the sensors |
| `brand/` | Icon of the integration, created with `scripts/make_icon.py` |

`portal/`, `models.py` and `errors.py` do not need Home Assistant. The check script and the portal tests therefore run without it, and a second data source such as the Minol app could be added. To keep it that way, `__init__.py` only imports Home Assistant when needed.

## Portal

### Login

The portal is an SAP system that uses Azure B2C as its login service (SAML):

1. Open the portal; it redirects to Azure B2C with `saml2idp=B2C-Minol-Tenant`.
2. Read the CSRF token and the transaction from the login page (`SETTINGS`).
3. Send e-mail and password to `SelfAsserted`.
4. Fetch the SAML response via `confirmed`.
5. Send the SAML response and the forms that follow to the portal until it sets the cookie `MYSAPSSO2`.

Points to note:

- **Do not quote cookies** (`quote_cookie=False`), otherwise the login cookies get corrupted.
- **Do not re-encode URLs**, otherwise the parameter `SAMLRequest` may become invalid.
- **Minol redirects to URLs with an explicit port `:443`.** The host comparison takes this into account.
- **One HTTP session per client**, because every login clears all cookies.

### Data retrieval

Path: `/minol.com~kundenportal~em~web/rest/EMData/`

| Endpoint | Returns |
|---|---|
| `getUserTenants` | Flats of the account |
| `getLayerInfo` | Available views and months |
| `readData` | Monthly values per room (`chart`) and meters (`table`) |

Each fetch calls `readData` once per kind of consumption. Hot water is requested twice, in kWh and in m³ (`valuesInKWH`).

In addition, there is one request per kind for Minol's comparison values:

| Kind | `refObject` | View | Compared with |
|---|---|---|---|
| Heating | `DIN_AVG` | `100EH` or `100KWH` | Standard value |
| Hot water (kWh) | `DIN_AVG` | `200` | Standard value |
| Cold water | `UPPER_LEVEL` | `300` | Average, presumably of the building |

If the answer to this request cannot be understood, it is logged and the consumption values are updated anyway.

One more request reads the portal's dashboard (`dlgKey` `dashboard`) for the share of the property. `dashBoardKey` `MO` returns the latest month, `PE` the year. Points to note:

- The portal ignores the requested period, so earlier months are not available.
- `NE` is the flat, `LG` the property. The portal calculates the share as `NE / (NE + LG)`, so it treats `LG` as the property without the flat. The integration does the same.
- The unit is always given as `KWH`, although cold water is in m³.

If this request fails, it is logged and everything else is updated anyway.

The portal may also report an expired session with status 200 and an HTML page. The client then logs in again once, unless the session has only just been created.

Unexpected data types lead to a `MinolProtocolError`. The message never contains the value, because it may be personal.

### Status flags

| Value | Meaning according to the portal |
|---|---|
| empty | Nothing special |
| `E` | Contains calculated substitute values |
| `F` | Not all values were transmitted by radio, or they were simulated by substitutes |
| `B` | `E` and `F` |

For any flag, the integration sets the attribute `provisional`.

## Home Assistant

### Sensors

| Sensor | Device | Value |
|---|---|---|
| Consumption last month, total | "Minol" | Per kind of consumption |
| Consumption last month, per room | Meter of the room | Hot water in kWh and m³ |
| Deviation from the comparison value | "Minol" | Last month in %, negative means less; unknown without a comparison value or if a room is missing |
| Share of property | "Minol" | Last month in %, per kind of consumption; attributes `month` and `property` (the portal's `LG` value) |
| Report month | "Minol" | Latest month with at least one value, e.g. `2026-11` |
| Last fetch | "Minol" | Last successful fetch; stays visible after errors |
| Reading | One device per meter | Latest reading; without a unit for heat cost allocators |
| Evaluation factor | Heat cost allocator | Weighs the units by radiator, already included in the kWh values. Disabled by default |

Consumption and comparison sensors have these attributes:

| Attribute | Shown as | Value |
|---|---|---|
| `month` | Month of consumption | e.g. `2026-11` |
| `status` | Data quality | `complete`, `substitute` (`E`), `incomplete` (`F`) or `substitute_and_incomplete` (`B`) |
| `provisional` | Provisional | `true` as soon as Minol sets a flag |
| `reference` | Standard or average | Comparison sensors only |

New rooms and meters are added automatically.

The answers used provide monthly values per room, not per meter. A room's consumption therefore only belongs to the meter's device if the room has exactly one meter with values. Otherwise it stays with "Minol", unless it is the only room: then it is left out because it equals the total.

**The consumption sensors and meter readings deliberately have no `state_class`.** Minol reports months in arrears, so Home Assistant would book them on the day they were fetched.

### Long-term statistics

| Statistic ID | Unit | Section of the energy dashboard |
|---|---|---|
| `minol:<user number>_heating_energy` | kWh | Gas |
| `minol:<user number>_hot_water_energy` | kWh | Gas |
| `minol:<user number>_hot_water_volume` | m³ | Water |
| `minol:<user number>_cold_water_volume` | m³ | Water |

If a kind of consumption has several rooms, each room with values also gets a statistic, e.g. `minol:<user number>_heating_energy_bad`. It is meant for charts. As a source of the energy dashboard it would count twice, because the room is already part of the total.

The shares of the property are stored as `minol:<user number>_heating_share`, `…_hot_water_share` and `…_cold_water_share` (mean values in %). Only the latest month can be fetched, so their history grows by one month at a time. Months during which Home Assistant was off are missing.

Each month is booked on the 1st at midnight German time, regardless of the time zone in Home Assistant. Otherwise, changing the time zone would double all months. For the consumption, with every fetch:

1. Read the existing months from the database.
2. Overwrite them with the values from the portal. If a total lacks a room that has values in other months, only overwrite with a higher value.
3. Recalculate and store all sums.

This way corrections are applied, and months that the portal no longer offers are kept. A missing value is never stored as 0. If the import fails, the sensors still show new values.

### Errors

| Error | Cause | Behaviour during operation |
|---|---|---|
| `MinolAuthError` | Credentials rejected | Asks for the password; no retry, to avoid a locked account |
| `MinolConnectionError` | Network or server | Tries again with the next fetch |
| `MinolProtocolError` | Unexpected answer, e.g. after a change of the portal | Tries again with the next fetch |

**Login lock:** If the setup itself fails, Home Assistant tries again every few minutes. To keep this from getting the account locked, the integration pauses after an error if it had sent the password: 1 hour after a `MinolConnectionError`, 11 hours after a `MinolProtocolError`. The lock applies to all flats of the account. A restart or a successful login in the setup dialog ends it. While it lasts, a repair issue explains it; like the lock, the issue is not stored and ends with a restart.

### Notifications

Automations can send the monthly report, corrections and problems to Telegram. [Notifications](notifications.md) contains templates. They use the sensors "Report month", "Last fetch", consumption and deviation, and the attributes `month` and `provisional`. If these are renamed, the templates must be adapted.

### Diagnostics download

It contains the state, the type of error (without its text), the views and months on offer, and whether each month has values. Only what `diagnostics.py` explicitly lists is exported: no credentials, names, numbers or measured values.

## Security

- Requests only go to `webservices.minol.com` and `minolauth.b2clogin.com`, even after redirects.
- Error messages contain no URLs, because these may include login tokens.
- Home Assistant stores the password unencrypted in its configuration, and therefore also in backups.
- HAR files contain passwords and are excluded by `.gitignore`.

## Development

Requirement: [uv](https://docs.astral.sh/uv/)

**Check the portal**

```powershell
uv run scripts/portal_check.py --no-login   # login page only, no credentials
uv run scripts/portal_check.py              # login and data retrieval
uv run scripts/portal_check.py --dashboard  # structure of the dashboard, texts and IDs masked
uv run scripts/portal_check.py --shares     # are shares of past months available?
```

**Portal tests** (Windows or Linux)

```powershell
uv run pytest
```

**Home Assistant tests** (Linux or WSL only)

```bash
export UV_PROJECT_ENVIRONMENT=~/.cache/minol-ha-venv   # separate from the Windows environment
uv run --group ha pytest
```

The two groups run separately because the Home Assistant test package blocks network access. Currently 72 portal tests and 60 Home Assistant tests pass (with 2026.10.4).

**Types:** `uv run --group ha mypy` (Linux or WSL) checks the integration with strict settings, like Home Assistant does for the integrations in its `.strict-typing`.

**Coverage:** The [quality scale](https://contributors.home-assistant.io/core/quality-scale/) asks for more than 95 % in every module. Neither group reaches that alone, so `scripts/check_coverage.py` checks the combined data; its docstring lists the commands. `quality_scale.yaml` records the state of every rule.

**Automatic checks:** On GitHub, `.github/workflows/checks.yml` runs both test groups, mypy, the coverage check, hassfest and the HACS check.

**Language:** Code and documentation are in English. German remains in `translations/de.json` and in the statistic names in `statistics.py`, because Home Assistant shows them to German users, and in terms defined by the portal.

**Install without HACS:** Copy `custom_components/minol` to `/config/custom_components/minol`, restart Home Assistant and add Minol under "Devices & services". Requires Home Assistant 2026.10 or later.

## Known limitations

- **Monthly values only**, the portal offers nothing finer.
- **No official interface:** Changes to the portal can break the integration. In that case, run the check script first.
- **Totals may be incomplete:** If a room has no value, the monthly total only counts the others. A downward correction is then not applied until the month is complete.
- **Removed meters:** If a room permanently stops having values, the comparison stays unknown until the portal no longer offers the room's old values either.
- **Rooms of the same name** are added up.

## Open

- Minol app as a second data source, if needed
