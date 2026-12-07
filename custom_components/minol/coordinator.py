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

from .const import CONF_USER_NUMBER, DOMAIN
from .errors import MinolAuthError, MinolError
from .models import Consumption
from .portal import PortalClient, create_cookie_jar
from .statistics import async_import_statistics

_LOGGER = logging.getLogger(__name__)

type MinolConfigEntry = ConfigEntry[MinolCoordinator]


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
            update_interval=timedelta(hours=12),
        )
        self.user_number: str = entry.data[CONF_USER_NUMBER]
        self.last_fetch: datetime | None = None
        self.client = create_client(hass, entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD])

    async def _async_update_data(self) -> list[Consumption]:
        try:
            data = await self.client.consumption(self.user_number)
        except MinolAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except MinolError as err:
            raise UpdateFailed(str(err)) from err
        await async_import_statistics(self.hass, self.config_entry.title, self.user_number, data)
        self.last_fetch = dt_util.utcnow()
        return data
