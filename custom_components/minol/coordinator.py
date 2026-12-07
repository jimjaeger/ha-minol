"""Fetch data from Minol twice a day."""

import logging
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import CONF_USER_NUMBER, DOMAIN
from .errors import MinolAuthError, MinolConnectionError, MinolError
from .models import Consumption
from .portal import PortalClient, create_cookie_jar
from .statistics import async_import_statistics

_LOGGER = logging.getLogger(__name__)

# Per account: no login before this time. Survives Home Assistant's setup retries, which
# would otherwise log in every few minutes and might get the account locked.
LOGIN_LOCKS: HassKey[dict[str, datetime]] = HassKey(f"{DOMAIN}_login_locks")

UPDATE_INTERVAL = timedelta(hours=12)

# Must end before the next regular fetch.
LOCK = UPDATE_INTERVAL - timedelta(hours=1)
LOCK_CONNECTION = timedelta(hours=1)

type MinolConfigEntry = ConfigEntry[MinolCoordinator]


def login_locks(hass: HomeAssistant) -> dict[str, datetime]:
    """Locks by e-mail address in lower case."""
    return hass.data.setdefault(LOGIN_LOCKS, {})


def create_client(hass: HomeAssistant, email: str, password: str) -> PortalClient:
    session = async_create_clientsession(hass, cookie_jar=create_cookie_jar())
    return PortalClient(session, email, password)


class MinolCoordinator(DataUpdateCoordinator[list[Consumption]]):
    config_entry: MinolConfigEntry

    def __init__(self, hass: HomeAssistant, entry: MinolConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.user_number: str = entry.data[CONF_USER_NUMBER]
        self._account: str = entry.data[CONF_EMAIL].lower()
        self.last_fetch: datetime | None = None
        self.client = create_client(hass, entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD])

    async def _async_update_data(self) -> list[Consumption]:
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
                lock = LOCK_CONNECTION if isinstance(err, MinolConnectionError) else LOCK
                locks[self._account] = dt_util.utcnow() + lock
            raise UpdateFailed(str(err)) from err
        locks.pop(self._account, None)
        try:
            await async_import_statistics(
                self.hass, self.config_entry.title, self.user_number, data
            )
        except Exception:  # sensors must not depend on the recorder
            _LOGGER.exception("Importing statistics failed, will retry with the next fetch")
        self.last_fetch = dt_util.utcnow()
        return data
