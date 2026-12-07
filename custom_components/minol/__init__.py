"""Minol integration for Home Assistant.

Home Assistant is only imported when needed, so that the portal client and its
check script also run without it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from .coordinator import MinolConfigEntry

PLATFORMS = ["sensor"]


async def async_setup_entry(hass: HomeAssistant, entry: MinolConfigEntry) -> bool:
    from .coordinator import MinolCoordinator

    coordinator = MinolCoordinator(hass, entry)
    entry.runtime_data = coordinator  # first, for diagnostics after a failed refresh
    await coordinator.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MinolConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
