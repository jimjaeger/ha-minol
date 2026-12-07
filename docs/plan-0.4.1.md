# Implementation plan 0.4.1: fix the findings of the code review

As of 7 December 2026. Status: implemented, checked on the real account and installed. Starting point: commit `77099e7` (version 0.4.0).

## Context

Minol-HA brings monthly values from the Minol customer portal into Home Assistant (HA). [implementation.md](implementation.md) describes the structure. A review found six defects, which this plan fixes:

| Step | Defect | Consequence |
|---|---|---|
| 1 | After errors the integration keeps logging in again | Minol might lock the account |
| 2 | Months depend on the time zone set in HA | After a change the history counts twice |
| 3 | Partial sums overwrite complete monthly values | Consumption in the history is too low |
| 4 | Types of the portal data are not checked | Crashes outside the error handling |
| 5 | An error during the statistics import aborts the fetch | All consumption sensors fail |
| 6 | The diagnostics download contains arbitrary error messages | Personal data could slip in |

**Unchanged:** entity IDs, `unique_id`s, statistic IDs, translation keys and stored configuration. The templates in [notifications.md](notifications.md) depend on them.

**The code examples** show the intended solution. Only step 6 had been tried out when this plan was written. Paths without a folder are in `custom_components/minol/`.

## Before starting

In the repository:

- [x] Commit pending changes: `README.md`, the documentation and this plan
- [x] Run both test groups. Expected: 21 portal tests and 34 HA tests pass

By the user:

- [x] **Time zone in HA:** German time, confirmed by the user. Step 2 is therefore possible without cleaning up data
- [ ] **Delete `minol.har` in the project folder.** The file is not in Git, but HAR recordings can contain passwords. Do not open or share it

### Running the tests

Portal tests (PowerShell, in the project folder):

```powershell
uv run --frozen pytest -q
```

HA tests (PowerShell, run in WSL):

```powershell
wsl -e bash -lc 'export UV_PROJECT_ENVIRONMENT=~/.cache/minol-ha-venv; cd /mnt/c/Source/private/minol-ha && uv run --frozen --group ha pytest -q -p no:cacheprovider'
```

`tests/conftest.py` selects `test_portal.py` or `test_ha.py` depending on the environment.

### Procedure

For each step: write the test, see it fail, fix the defect, run both test groups, commit. Step 4 must come before step 5, otherwise 5 hides invalid data. The others are independent.

## Step 1: Limit logins

**Cause:** If the setup fails, HA repeats it at growing intervals of up to 10 minutes. Each attempt builds a new `PortalClient` in `coordinator.py`, which logs in again. If the portal rejects the fresh session, `PortalClient._call` even logs in a second time.

**Solution:** A lock per account in `hass.data`. It survives setup attempts, but not a restart of HA.

| Error after the password was sent | Lock |
|---|---|
| `MinolProtocolError` | 11 hours |
| `MinolConnectionError` | 1 hour |
| `MinolAuthError` | None: HA asks for the password and does not try again |

11 instead of 12 hours, so that the lock reliably ends before the next regular fetch.

**`portal/auth.py`:** `login` receives the parsed login page as a parameter. Its first line with `open_login` is removed.

```python
async def login(http: PortalHttp, page: LoginPage, email: str, password: str) -> None:
```

**`portal/client.py`:** `__init__` gets `self.password_sent = False`.

```python
async def _log_in(self) -> None:
    self._http.session.cookie_jar.clear()
    page = parse_login_page((await open_login(self._http)).text)
    self.password_sent = True
    await login(self._http, page, self._email, self._password)
    self._logged_in = True

async def _call(self, method: str, name: str, body: dict | None = None) -> Any:
    for _ in range(2):
        fresh = not self._logged_in
        if fresh:
            await self._log_in()
        try:
            return await self._call_once(method, name, body)
        except _SessionExpired:
            self._logged_in = False
            if fresh:  # another login would not help
                break
    raise MinolProtocolError("Portal rejected a fresh session")
```

**`coordinator.py`:**

```python
# Per account: no login before this time. Survives HA's setup retries.
LOGIN_LOCKS: HassKey[dict[str, datetime]] = HassKey(f"{DOMAIN}_login_locks")


def login_locks(hass: HomeAssistant) -> dict[str, datetime]:
    return hass.data.setdefault(LOGIN_LOCKS, {})
```

`HassKey` comes from `homeassistant.util.hass_dict`. `__init__` gets `self._account = entry.data[CONF_EMAIL].lower()`. The fetch becomes:

```python
locks = login_locks(self.hass)
until = locks.get(self._account)
if until and dt_util.utcnow() < until:
    raise UpdateFailed(f"Paused until {until.isoformat()} to protect the account")
self.client.password_sent = False
try:
    data = await self.client.consumption(self.user_number)
except MinolAuthError as err:
    raise ConfigEntryAuthFailed(str(err)) from err
except MinolError as err:
    if self.client.password_sent:
        hours = 1 if isinstance(err, MinolConnectionError) else 11
        locks[self._account] = dt_util.utcnow() + timedelta(hours=hours)
    raise UpdateFailed(str(err)) from err
locks.pop(self._account, None)
```

**`config_flow.py`:** After a successful `tenants()` in `_async_log_in`, remove the lock: `login_locks(self.hass).pop(email.lower(), None)`.

**Tests**

- `test_portal.py`: `test_permanently_rejected_session_stops` now expects 1 login instead of 2. `test_expired_session_logs_in_again` stays at 2.
- `test_ha.py`, new: let `consumption` set `client.password_sent = True` and raise an error through a `side_effect` function. Otherwise the mock has no meaningful value for this attribute.

| Test | Expectation |
|---|---|
| Protocol error, then reload | `consumption` called only once |
| Then move the clock forward 11 hours (`freezer`), reload | Called again |
| Connection error, 1 hour | Called again |
| Error without the password having been sent | No lock |
| Successful login in the dialog | Lock removed |

**Commit:** `Limit logins after errors`

## Step 2: Fixed time zone for months

**Cause:** `_month_start` in `statistics.py` uses HA's time zone. When changing from Berlin to UTC, new rows appeared next to the old ones; in a trial the sum rose from 16.5 to 33 kWh.

**Solution** in `statistics.py`:

```python
# Not Home Assistant's: changing that would add every month a second time.
TIME_ZONE = ZoneInfo("Europe/Berlin")


def _month_start(month: str) -> datetime:
    return dt_util.as_utc(datetime(int(month[:4]), int(month[4:]), 1, tzinfo=TIME_ZONE))
```

**Existing data:** The user's installation runs on German time, so its rows remain valid. With a different time, the update itself would double the months. There, the `minol:` statistics would have to be deleted first, losing months that the portal no longer offers.

**Test** in `test_ha.py`: set up, remember `rows()`, set the time zone to UTC, refresh, set the time zone back to Berlin, compare `rows()`. Setting it back is necessary because `rows()` returns local time.

**Commit:** `Book months independently of the configured time zone`

## Step 3: Detect partial sums

**Cause:** `Consumption.totals()` only adds up rooms that have a value. If a room drops out later, the import overwrites the complete value, in a trial 11.5 with 10 kWh. The comparison with the standard value is then wrong as well.

**Rule:** A sum is partial if a room has no value in this month but has one in any other month. Rooms without any values do not count.

**`models.py`:** `MonthlyValue` gets `partial: bool = False` as its last field. In `totals()`:

```python
known = [
    {item.month for item in series if item.value is not None}
    for series in self.rooms.values()
]
# for each month:
partial = any(months_with_value and month not in months_with_value for months_with_value in known)
```

**`statistics.py`**, loop in `_async_import`:

```python
for month in months:
    if month.value is None:
        continue
    start = _month_start(month.month)
    # A room is missing, so a lower sum is no correction.
    if month.partial and start in values and month.value <= values[start]:
        continue
    values[start] = month.value
```

**`sensor.py`:** `ComparisonSensor.native_value` returns `None` if `own.partial` is set. The Telegram templates then leave out the comparison.

**Deliberate limitations** (add to `implementation.md`):

- A downward correction is not applied until the month is complete.
- If a meter is removed permanently, the comparison stays "unknown" until the portal no longer offers values of this room.

**Tests** in `test_ha.py`, based on `HEATING` (April: bathroom 10.0 and kitchen 1.5):

| New April values (bathroom, kitchen) | Expected sum in April |
|---|---|
| 10.0 and missing, kitchen has values in another month | 11.5 (kept) |
| 12.0 and missing, otherwise as above | 12.0 |
| 8.0 and 1.0 | 9.0 |

In addition: a partial sum in the last month makes the comparison `unknown`.

**Commit:** `Keep complete months when a room is missing`

## Step 4: Validate portal data

**Cause:** The parsers only check whether fields exist. A value `"1,5"` is accepted and only causes a `TypeError` in `totals()`. Invalid redirect URLs also raise `ValueError` instead of `MinolError`.

**`portal/client.py`:**

```python
def _number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise MinolProtocolError("Expected a number")
    return value


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise MinolProtocolError("Expected text")
    return value


def _month(value: Any) -> str:
    if not re.fullmatch(r"20[0-9]{2}(0[1-9]|1[0-2])", _text(value)):
        raise MinolProtocolError("Expected a month")
    return value
```

Error messages never contain the value itself, which could be personal.

| Place | Field | Check |
|---|---|---|
| `tenants` | `userNumber` | `_text` |
| `consumption` | `key` of periods of type `CALMONTH` | `_month` |
| `consumption` | `key` of the views | `_text` |
| `parse_reference` | `categoryInt`, `value` | `_month`, `_number` |
| `parse_consumption` | `categoryInt`, `value` | `_month`, `_number` |
| `parse_consumption` | `keyFigure`, `gerNr`, `unit` | `_text` |
| `parse_consumption` | `raum` | `_text(row["raum"] or "")` |
| `parse_consumption` | `ablesung` | `_number` |
| `parse_consumption` | `bewertung` | `_number(row.get("bewertung")) or None` |
| `parse_consumption` | `valueStatus` | `_text` unless empty |

**`portal/http.py`:** `same_origin` returns `False` on `ValueError`. New:

```python
def join_url(base: str, target: str) -> str:
    try:
        return urljoin(base, target)
    except ValueError:
        raise MinolProtocolError("Invalid URL in login flow") from None
```

`join_url` replaces `urljoin` in `http.py` (once) and `auth.py` (twice).

**Tests** in `test_portal.py`:

- `parse_consumption` with the values `"1,5"`, `True`, `nan` and the months `"202613"`, `202601`, `""`: `MinolProtocolError` each time
- `consumption()` with a number as a period: `MinolProtocolError`
- Extend `test_only_known_hosts` by `https://webservices.minol.com:abc/` and `https://[bad/`
- `join_url` with `https://[bad/`: `MinolProtocolError`

**Then check on the real account** whether the assumed types are right. The user enters the password themselves:

```powershell
uv run scripts/portal_check.py
```

If it reports an error, relax the check in question.

**Commit:** `Validate portal data`

## Step 5: Separate the sensors from the statistics import

**Cause:** `_async_update_data` calls `async_import_statistics` without protection.

**Solution** in `coordinator.py`:

```python
try:
    await async_import_statistics(self.hass, self.config_entry.title, self.user_number, data)
except Exception:  # sensors must not depend on the recorder
    _LOGGER.exception("Importing statistics failed, will retry with the next fetch")
```

**Test** in `test_ha.py`: patch `custom_components.minol.coordinator.async_import_statistics` with `RuntimeError`. The entry is `LOADED`, the heating sensor shows 5.0 and the log contains the message.

**Commit:** `Keep sensors working when the statistics import fails`

## Step 6: Diagnostics download without error messages

**Cause:** `diagnostics.py` exports `entry.reason`. After a failed setup it also contains the text of unexpected exceptions.

**Solution:** Only export the type of the error. For this, the coordinator must be available even after a failed setup.

1. `__init__.py`: set `entry.runtime_data = coordinator` before `async_config_entry_first_refresh()`
2. `diagnostics.py`: remove `"reason": entry.reason` and write `for item in coordinator.data or []`. `data` is `None` after a failed setup

Tried out with a protocol error, a login error and an unexpected error: `last_error` contains the type each time, the text is absent. Of the existing tests, only the following one fails.

**Test:** Adapt `test_diagnostics_after_failed_setup` and extend it by `ValueError("secret message")`. `last_error` is `["UpdateFailed", "MinolProtocolError"]` or `["ValueError"]` respectively, and the error message is not in the download.

**Commit:** `Remove error messages from diagnostics`

## Completion

- [x] Version 0.4.1 in `manifest.json` and `pyproject.toml`; then `uv lock`
- [x] Both test groups pass
- [x] Adapt `implementation.md`: version, number of tests, login lock, time zone, partial sums, diagnostics
- [x] Commit `Release 0.4.1`

By the user:

- [ ] Note the monthly sums in the energy dashboard and create an HA backup
- [x] Copy `custom_components/minol` to `/config/custom_components/minol` and restart HA
- [x] Check: sensors have values and the monthly sums are right

**Way back:** Install the folder from `77099e7`. Only the backup restores changed statistics.

## Later

These topics are not part of 0.4.1 and need a plan of their own before implementation.

| Topic | Problem | Direction |
|---|---|---|
| CI | Tests only run by hand | GitHub Actions with both test groups, ruff, hassfest and the HACS check |
| Publishing | No license; the manifest lacks `documentation`, `issue_tracker` and `codeowners` | The user must decide on the license and GitHub address |
| Scattered mappings | A new kind of consumption affects tables in `models.py`, `portal/client.py`, `statistics.py` and `sensor.py` | One table for the portal, one for HA |
| Portal codes in the model | `models.py` is meant to be independent of the source, but contains `KWH`, `M3` and `E/F/B` | Translate them in `portal/` |
| Similar room names | "Bad 1" and "Bad-1" share a statistic ID | Only extend colliding IDs |
