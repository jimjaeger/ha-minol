# Umsetzungsplan 0.4.1: Fehler aus dem Code-Review beheben

Stand: 7. Dezember 2026. Status: umgesetzt, noch nicht am echten Konto geprüft und installiert. Ausgangspunkt: Commit `af9707e` (Version 0.4.0).

## Kontext

Minol-HA liest Monatswerte aus dem Minol-Kundenportal in Home Assistant (HA) ein. Der Aufbau steht in [implementierung.md](implementierung.md). Ein Review fand sechs Fehler, die dieser Plan behebt:

| Schritt | Fehler | Folge |
|---|---|---|
| 1 | Nach Fehlern meldet sich die Integration ständig neu an | Minol könnte das Konto sperren |
| 2 | Monate hängen an der in HA eingestellten Zeitzone | Nach einem Wechsel zählt die Historie doppelt |
| 3 | Teilsummen überschreiben vollständige Monatswerte | Verbrauch in der Historie zu niedrig |
| 4 | Portaldaten werden nicht auf Typen geprüft | Abstürze außerhalb der Fehlerbehandlung |
| 5 | Ein Fehler beim Statistik-Import bricht den Abruf ab | Alle Verbrauchssensoren fallen aus |
| 6 | Der Diagnose-Export enthält beliebige Fehlertexte | Persönliche Daten könnten hineingeraten |

**Unverändert bleiben:** Entitäts-IDs, `unique_id`s, Statistik-IDs, Übersetzungsschlüssel und gespeicherte Konfiguration. Die Vorlagen in [benachrichtigungen.md](benachrichtigungen.md) hängen davon ab.

**Codebeispiele** zeigen die vorgesehene Lösung. Nur Schritt 6 wurde bereits ausprobiert. Pfade ohne Ordner liegen in `custom_components/minol/`.

## Vor dem Start

Im Repository:

- [x] Offene Änderungen committen: `README.md`, `docs/implementierung.md`, `docs/benachrichtigungen.md` und dieser Plan
- [x] Beide Testgruppen ausführen. Erwartet: 21 Portaltests und 34 HA-Tests bestehen

Durch den Nutzer:

- [x] **Zeitzone in HA:** deutsche Zeit, vom Nutzer bestätigt. Schritt 2 ist damit ohne Datenbereinigung möglich
- [ ] **`minol.har` im Projektordner löschen.** Die Datei ist nicht in Git, HAR-Aufzeichnungen können aber Passwörter enthalten. Nicht öffnen oder weitergeben

### Tests ausführen

Portaltests (PowerShell, im Projektordner):

```powershell
uv run --frozen pytest -q
```

HA-Tests (PowerShell, laufen in WSL):

```powershell
wsl -e bash -lc 'export UV_PROJECT_ENVIRONMENT=~/.cache/minol-ha-venv; cd /mnt/c/Source/private/minol-ha && uv run --frozen --group ha pytest -q -p no:cacheprovider'
```

`tests/conftest.py` wählt je nach Umgebung `test_portal.py` oder `test_ha.py`.

### Vorgehen

Je Schritt: Test schreiben, Fehlschlag sehen, beheben, beide Testgruppen ausführen, committen. Schritt 4 muss vor Schritt 5 kommen, sonst verdeckt 5 ungültige Daten. Die übrigen sind unabhängig.

## Schritt 1: Logins begrenzen

**Ursache:** Scheitert die Einrichtung, wiederholt HA sie mit wachsendem Abstand, höchstens 10 Minuten. Jeder Versuch baut in `coordinator.py` einen neuen `PortalClient`, der sich neu anmeldet. Lehnt das Portal die frische Sitzung ab, meldet sich `PortalClient._call` sogar ein zweites Mal an.

**Lösung:** Eine Sperre je Konto in `hass.data`. Sie überdauert Setup-Versuche, aber keinen Neustart von HA.

| Fehler, nachdem das Passwort gesendet wurde | Sperre |
|---|---|
| `MinolProtocolError` | 11 Stunden |
| `MinolConnectionError` | 1 Stunde |
| `MinolAuthError` | Keine: HA fragt nach dem Passwort und versucht es nicht erneut |

11 statt 12 Stunden, damit die Sperre sicher vor dem nächsten regulären Abruf endet.

**`portal/auth.py`:** `login` erhält die gelesene Anmeldeseite als Parameter. Die erste Zeile mit `open_login` entfällt dort.

```python
async def login(http: PortalHttp, page: LoginPage, email: str, password: str) -> None:
```

**`portal/client.py`:** In `__init__` kommt `self.password_sent = False` hinzu.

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

`HassKey` stammt aus `homeassistant.util.hass_dict`. In `__init__` kommt `self._account = entry.data[CONF_EMAIL].lower()` hinzu. Der Abruf wird zu:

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

**`config_flow.py`:** Nach erfolgreichem `tenants()` in `_async_log_in` die Sperre aufheben: `login_locks(self.hass).pop(email.lower(), None)`.

**Tests**

- `test_portal.py`: `test_permanently_rejected_session_stops` erwartet jetzt 1 Login statt 2. `test_expired_session_logs_in_again` bleibt bei 2.
- `test_ha.py`, neu: `consumption` per `side_effect`-Funktion `client.password_sent = True` setzen und einen Fehler werfen lassen. Der Mock hat dieses Attribut sonst nicht sinnvoll belegt.

| Test | Erwartung |
|---|---|
| Protokollfehler, dann Reload | `consumption` nur einmal aufgerufen |
| Danach Uhr 11 Stunden vorstellen (`freezer`), Reload | Wird wieder aufgerufen |
| Verbindungsfehler, 1 Stunde | Wird wieder aufgerufen |
| Fehler ohne gesendetes Passwort | Keine Sperre |
| Erfolgreiche Anmeldung im Dialog | Sperre aufgehoben |

**Commit:** `Limit logins after errors`

## Schritt 2: Feste Zeitzone für Monate

**Ursache:** `_month_start` in `statistics.py` nutzt die Zeitzone von HA. Beim Wechsel von Berlin auf UTC entstanden neben den alten Zeilen neue; die Summe stieg im Versuch von 16,5 auf 33 kWh.

**Lösung** in `statistics.py`:

```python
# Not Home Assistant's: changing that would add every month a second time.
TIME_ZONE = ZoneInfo("Europe/Berlin")


def _month_start(month: str) -> datetime:
    return dt_util.as_utc(datetime(int(month[:4]), int(month[4:]), 1, tzinfo=TIME_ZONE))
```

**Bestehende Daten:** Die Installation des Nutzers läuft mit deutscher Zeit, ihre Zeilen bleiben gültig. Bei einer anderen Uhrzeit würde das Update selbst die Monate verdoppeln. Dort müsste man die `minol:`-Statistiken vorher löschen und würde Monate verlieren, die das Portal nicht mehr anbietet.

**Test** in `test_ha.py`: einrichten, `rows()` merken, Zeitzone auf UTC stellen, aktualisieren, Zeitzone zurück auf Berlin, `rows()` vergleichen. Das Zurückstellen ist nötig, weil `rows()` Ortszeit ausgibt.

**Commit:** `Book months independently of the configured time zone`

## Schritt 3: Teilsummen erkennen

**Ursache:** `Consumption.totals()` summiert nur vorhandene Räume. Fällt später ein Raum aus, überschreibt der Import den vollständigen Wert, im Versuch 11,5 durch 10 kWh. Auch der Vergleich mit dem Normwert stimmt dann nicht.

**Regel:** Eine Summe ist eine Teilsumme, wenn ein Raum in diesem Monat keinen Wert hat, in irgendeinem anderen aber schon. Räume ganz ohne Werte zählen nicht.

**`models.py`:** `MonthlyValue` erhält als letztes Feld `partial: bool = False`. In `totals()`:

```python
known = [
    {item.month for item in series if item.value is not None}
    for series in self.rooms.values()
]
# je Monat:
partial = any(months_with_value and month not in months_with_value for months_with_value in known)
```

**`statistics.py`**, Schleife in `_async_import`:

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

**`sensor.py`:** `ComparisonSensor.native_value` liefert bei `own.partial` den Wert `None`. Die Telegram-Vorlagen lassen den Vergleich dann weg.

**Bewusste Grenzen** (in `implementierung.md` aufnehmen):

- Eine Korrektur nach unten kommt erst an, wenn der Monat vollständig ist.
- Wird ein Zähler dauerhaft entfernt, bleibt der Vergleich „unbekannt“, bis das Portal keine Werte dieses Raums mehr anbietet.

**Tests** in `test_ha.py`, ausgehend von `HEATING` (April: Bad 10,0 und Küche 1,5):

| Neue Aprilwerte (Bad, Küche) | Erwartete Summe im April |
|---|---|
| 10,0 und fehlt, Küche hat Werte in einem anderen Monat | 11,5 (bleibt) |
| 12,0 und fehlt, sonst wie oben | 12,0 |
| 8,0 und 1,0 | 9,0 |

Dazu: Teilsumme im letzten Monat ergibt beim Vergleich `unknown`.

**Commit:** `Keep complete months when a room is missing`

## Schritt 4: Portaldaten prüfen

**Ursache:** Die Parser prüfen nur, ob Felder vorhanden sind. Ein Wert `"1,5"` wird übernommen und löst erst in `totals()` einen `TypeError` aus. Auch ungültige Weiterleitungs-URLs lösen `ValueError` statt `MinolError` aus.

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

Fehlertexte nennen nie den Wert selbst, er könnte persönlich sein.

| Stelle | Feld | Prüfung |
|---|---|---|
| `tenants` | `userNumber` | `_text` |
| `consumption` | `key` der Perioden vom Typ `CALMONTH` | `_month` |
| `consumption` | `key` der Ansichten | `_text` |
| `parse_reference` | `categoryInt`, `value` | `_month`, `_number` |
| `parse_consumption` | `categoryInt`, `value` | `_month`, `_number` |
| `parse_consumption` | `keyFigure`, `gerNr`, `unit` | `_text` |
| `parse_consumption` | `raum` | `_text(row["raum"] or "")` |
| `parse_consumption` | `ablesung` | `_number` |
| `parse_consumption` | `bewertung` | `_number(row.get("bewertung")) or None` |
| `parse_consumption` | `valueStatus` | `_text`, falls nicht leer |

**`portal/http.py`:** `same_origin` gibt bei `ValueError` `False` zurück. Neu:

```python
def join_url(base: str, target: str) -> str:
    try:
        return urljoin(base, target)
    except ValueError:
        raise MinolProtocolError("Invalid URL in login flow") from None
```

`join_url` ersetzt `urljoin` in `http.py` (einmal) und `auth.py` (zweimal).

**Tests** in `test_portal.py`:

- `parse_consumption` mit Wert `"1,5"`, `True`, `nan` und Monat `"202613"`, `202601`, `""`: jeweils `MinolProtocolError`
- `consumption()` mit einer Zahl als Periode: `MinolProtocolError`
- `test_only_known_hosts` um `https://webservices.minol.com:abc/` und `https://[bad/` erweitern
- `join_url` mit `https://[bad/`: `MinolProtocolError`

**Danach am echten Konto prüfen**, ob die angenommenen Typen stimmen. Das Passwort gibt der Nutzer selbst ein:

```powershell
uv run scripts/portal_check.py
```

Meldet es einen Fehler, die passende Prüfung lockern.

**Commit:** `Validate portal data`

## Schritt 5: Sensoren vom Statistik-Import trennen

**Ursache:** `_async_update_data` ruft `async_import_statistics` ungeschützt auf.

**Lösung** in `coordinator.py`:

```python
try:
    await async_import_statistics(self.hass, self.config_entry.title, self.user_number, data)
except Exception:  # sensors must not depend on the recorder
    _LOGGER.exception("Importing statistics failed, will retry with the next fetch")
```

**Test** in `test_ha.py`: `custom_components.minol.coordinator.async_import_statistics` mit `RuntimeError` patchen. Der Eintrag ist `LOADED`, der Heizungssensor zeigt 5,0 und das Protokoll enthält die Meldung.

**Commit:** `Keep sensors working when the statistics import fails`

## Schritt 6: Diagnose-Export ohne Fehlertexte

**Ursache:** `diagnostics.py` gibt `entry.reason` aus. Dort steht nach gescheiterter Einrichtung auch der Text unerwarteter Exceptions.

**Lösung:** Nur den Fehlertyp ausgeben. Dafür muss der Coordinator auch nach gescheiterter Einrichtung erreichbar sein.

1. `__init__.py`: `entry.runtime_data = coordinator` vor `async_config_entry_first_refresh()` setzen
2. `diagnostics.py`: `"reason": entry.reason` entfernen und `for item in coordinator.data or []` schreiben. `data` ist nach gescheiterter Einrichtung `None`

Ausprobiert mit Protokoll-, Anmelde- und unerwartetem Fehler: `last_error` nennt jeweils den Typ, der Text fehlt. Von den bestehenden Tests schlägt nur der folgende fehl.

**Test:** `test_diagnostics_after_failed_setup` anpassen und um `ValueError("secret message")` erweitern. `last_error` ist `["UpdateFailed", "MinolProtocolError"]` beziehungsweise `["ValueError"]`, der Fehlertext steht nicht im Export.

**Commit:** `Remove error messages from diagnostics`

## Abschluss

- [x] Version 0.4.1 in `manifest.json` und `pyproject.toml`; danach `uv lock`
- [x] Beide Testgruppen bestehen
- [x] `implementierung.md` anpassen: Version, Testzahlen, Login-Sperre, Zeitzone, Teilsummen, Diagnose
- [x] Commit `Release 0.4.1`

Durch den Nutzer:

- [ ] Monatssummen im Energie-Dashboard notieren und ein HA-Backup anlegen
- [ ] `custom_components/minol` nach `/config/custom_components/minol` kopieren und HA neu starten
- [ ] Prüfen: Sensoren haben Werte, Monatssummen stimmen, keine `minol`-Fehler im Protokoll

**Rückweg:** Ordner aus `af9707e` einspielen. Geänderte Statistiken stellt nur das Backup wieder her.

## Später

Diese Punkte gehören nicht zu 0.4.1 und brauchen vor der Umsetzung einen eigenen Plan.

| Thema | Problem | Richtung |
|---|---|---|
| CI | Tests laufen nur von Hand | GitHub Actions mit beiden Testgruppen, ruff, hassfest und HACS-Prüfung |
| Veröffentlichung | Keine Lizenz; im Manifest fehlen `documentation`, `issue_tracker` und `codeowners` | Nutzer muss Lizenz und GitHub-Adresse festlegen |
| Verstreute Zuordnungen | Eine neue Verbrauchsart betrifft Tabellen in `models.py`, `portal/client.py`, `statistics.py` und `sensor.py` | Eine Tabelle fürs Portal, eine für HA |
| Portalcodes im Modell | `models.py` soll quellenunabhängig sein, enthält aber `KWH`, `M3` und `E/F/B` | In `portal/` übersetzen |
| Ähnliche Raumnamen | „Bad 1“ und „Bad-1“ teilen sich eine Statistik-ID | Nur kollidierende IDs ergänzen |
