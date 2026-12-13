"""Minol integration for Home Assistant.

Home Assistant is only imported when needed, so that the portal client and its
check script also run without it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.device_registry import DeviceEntry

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


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: MinolConfigEntry, device: DeviceEntry
) -> bool:
    """Let the user delete the device of a meter that no longer has a reading.

    Not done automatically: the portal might only miss the reading for a while.
    """
    from .const import DOMAIN

    coordinator = entry.runtime_data
    current = {coordinator.user_number} | {
        f"{coordinator.user_number}_{meter.number}"
        for item in coordinator.data or []
        for meter in item.meters
        if meter.reading is not None
    }
    return not any(
        domain == DOMAIN and identifier in current for domain, identifier in device.identifiers
    )
