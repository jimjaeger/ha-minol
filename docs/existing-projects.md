# Analysis of existing Minol projects

As of 7 December 2026

## Result

There are two native Home Assistant integrations, two MQTT add-ons and one Python library for Minol. As far as we could determine, none of them combines both:

- automatic login with e-mail and password
- import of the monthly history as long-term statistics for the energy dashboard

This gap justifies an integration of our own. If you only need sensors per meter, [ha-minol-verbrauchsanzeige](https://github.com/andyblenk/ha-minol-verbrauchsanzeige) already does the job.

## Basis of the analysis

We searched GitHub (repositories and code), the HACS catalogue and the web. We evaluated READMEs, file lists, issue titles and, for some projects, parts of the code. **No project was installed or run.** Statements about features are therefore mostly based on each project's documentation.

## Overview

| Project | Type | Access | History in the energy dashboard | License | Last push | Stars |
|---|---|---|---|---|---|---|
| [andyblenk/ha-minol-verbrauchsanzeige](https://github.com/andyblenk/ha-minol-verbrauchsanzeige) | Integration, in the HACS catalogue | Web portal | No import found | MIT | 2026-11-20 | 3 |
| [Asdoos/Minol](https://github.com/Asdoos/Minol) | Integration, HACS custom repository | API of the Minol app | Yes | MIT according to README, no license file | 2026-11-14 | 0 |
| [Gr4ph1xZ/Minol-MQTT-Bridge](https://github.com/Gr4ph1xZ/Minol-MQTT-Bridge) | Add-on with MQTT | Web portal via Playwright | No, history only as an attribute | MIT | 2026-05-10 | 14 |
| [23Phantom08/ha_addons](https://github.com/23Phantom08/ha_addons) | Add-on with MQTT | Web portal via Playwright | Not documented | MIT | 2026-03-15 | 2 |
| [BastiOfBerlin/minol](https://github.com/BastiOfBerlin/minol) | Python library and CLI | Web portal | Not applicable | MIT | 2026-03-18 | 0 |

## The projects in detail

### andyblenk/ha-minol-verbrauchsanzeige

Integration `minol_portal`, version 0.3.6, for Home Assistant 2026.9.4 or later.

**Strengths**

- Login without a browser (SAML via Azure B2C), without additional Python packages
- Logs in again by itself when the session has expired
- One device per meter, several flats possible
- Stores monthly values permanently and applies later corrections

**Weaknesses**

- No import of long-term statistics in the code we checked (`sensor.py`, `history.py`, `coordinator.py`). Past months therefore do not appear in the energy dashboard.
- No tests in the repository
- With several flats, the ID of the unit must be entered by hand

**For us:** the best model for login and data retrieval.

### Asdoos/Minol

Integration `minol_energy`, version 0.9.0.

**Strengths**

- Imports all months since moving in as long-term statistics
- Additional CO₂ and cost sensors
- Has tests and a diagnostics download

**Weaknesses**

- During setup, the user must copy a URL from the browser
- The refresh token is valid for 14 days; if Home Assistant is off for longer, a new login is necessary
- Uses credentials of the Minol app that are stored in the code
- Minol shut down the previous way of logging in in November 2026
- Only one setup per Home Assistant instance (`single_config_entry`)

**For us:** a model for the statistics import. Without a license file, we do not reuse any code.

### Gr4ph1xZ/Minol-MQTT-Bridge

**Strengths**

- Sensors are created automatically via MQTT discovery
- Values per room and comparison with the DIN average

**Weaknesses**

- Needs Playwright including a browser, and an MQTT broker
- Open issues about units ([#3](https://github.com/Gr4ph1xZ/Minol-MQTT-Bridge/issues/3)), `state_class` ([#11](https://github.com/Gr4ph1xZ/Minol-MQTT-Bridge/issues/11)) and negative monthly values ([#13](https://github.com/Gr4ph1xZ/Minol-MQTT-Bridge/issues/13))

**For us:** the issues show which mistakes to avoid.

### 23Phantom08/ha_addons

Collection of add-ons, including one for Minol.

**Strengths**

- Sensors for the current and the previous billing period

**Weaknesses**

- Playwright, at least 512 MB RAM according to the README, plus an MQTT broker
- Converts hot water with the fixed factor 58.15
- Hides zero values, although 0 is a valid value, e.g. for heating in summer

**For us:** not a model.

### BastiOfBerlin/minol

Asynchronous library based on `aiohttp`, also on PyPI. According to the README, the main repository is on [Codeberg](https://codeberg.org/BastiOfBerlin/minol).

**Strengths**

- Login documented step by step ([DEVELOPMENT.md](https://github.com/BastiOfBerlin/minol/blob/HEAD/DEVELOPMENT.md))
- Has tests

**Weaknesses**

- No connection to Home Assistant
- The user number must be provided

**For us:** a reference for login and troubleshooting.

### Not considered further

- [HaMaKac/MinolZennerScraper](https://github.com/HaMaKac/MinolZennerScraper): Selenium script from 2022, unrelated to Home Assistant
- [BrfSkagagard/collect-data-from-minol](https://github.com/BrfSkagagard/collect-data-from-minol): last updated in 2016

## Conclusions for our integration

| Decision | Reason |
|---|---|
| Native integration instead of an add-on | Needs neither a browser nor an MQTT broker |
| Web portal instead of the app API | Login with e-mail and password, no credentials of someone else's app |
| Import long-term statistics | Closes the gap; the past appears under the right month |
| No `total_increasing` for monthly values | Asdoos reports having lost 43 to 53 % of the consumption with it |
| Recalculate corrections from the affected month on | The portal flags some values, presumably as estimated |
| Do not store missing values as 0 | 0 is a valid consumption |
| Identify devices by their device number | Rooms can have several meters, meters get replaced |

## Risks

- **No official interface:** Minol can change the login or the data format at any time. This applies to all projects mentioned.
- **Monthly values:** In our recording, the portal only offers month, quarter and year. Daily values are not possible this way.
- **License:** If MIT-licensed code is reused, the copyright notice must be kept.
