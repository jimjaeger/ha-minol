"""Fetch data from Minol twice a day."""

import logging
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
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


def local_time(time: datetime) -> str:
    return dt_util.as_local(time).strftime("%Y-%m-%d %H:%M")


def start_pause(hass: HomeAssistant, email: str, duration: timedelta) -> None:
    """Pause the account's logins and tell the user why. Both end with a restart."""
    until = dt_util.utcnow() + duration
    login_locks(hass)[email.lower()] = until
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"logins_paused_{email.lower()}",
        is_fixable=False,
        is_persistent=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="logins_paused",
        translation_placeholders={"email": email, "until": local_time(until)},
    )


def end_pause(hass: HomeAssistant, email: str) -> None:
    login_locks(hass).pop(email.lower(), None)
    ir.async_delete_issue(hass, DOMAIN, f"logins_paused_{email.lower()}")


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
        self._email: str = entry.data[CONF_EMAIL]
        self.last_fetch: datetime | None = None
        self.client = create_client(hass, entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD])

    async def _async_update_data(self) -> list[Consumption]:
        until = login_locks(self.hass).get(self._email.lower())
        if until and dt_util.utcnow() < until:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="paused",
                translation_placeholders={"until": local_time(until)},
            )
        self.client.password_sent = False
        try:
            data = await self.client.consumption(self.user_number)
        except MinolAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except MinolError as err:
            connection = isinstance(err, MinolConnectionError)
            if self.client.password_sent:
                start_pause(self.hass, self._email, LOCK_CONNECTION if connection else LOCK)
            # The message never contains personal data, see portal/.
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect" if connection else "unexpected_answer",
                translation_placeholders={"error": str(err)},
            ) from err
        end_pause(self.hass, self._email)
        try:
            await async_import_statistics(
                self.hass, self.config_entry.title, self.user_number, data
            )
        except Exception:  # sensors must not depend on the recorder
            _LOGGER.exception("Importing statistics failed, will retry with the next fetch")
        self.last_fetch = dt_util.utcnow()
        return data
