"""Diagnostics download.

Lists what to export instead of what to hide, so nothing personal slips in.
"""

from typing import Any

from homeassistant.core import HomeAssistant

from .coordinator import MinolConfigEntry, MinolCoordinator


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: MinolConfigEntry
) -> dict[str, Any]:
    result: dict[str, Any] = {"state": entry.state.value}
    # Missing before the first setup, e.g. if the integration is disabled
    coordinator: MinolCoordinator | None = getattr(entry, "runtime_data", None)
    if coordinator is None:
        return result
    error = coordinator.last_exception
    last_fetch = coordinator.last_fetch
    return result | {
        "last_fetch": last_fetch.isoformat() if last_fetch else None,
        "last_update_success": coordinator.last_update_success,
        # Only the type: messages of unexpected errors might contain anything.
        "last_error": [type(e).__name__ for e in (error, error.__cause__) if e] if error else None,
        "portal_views": coordinator.client.views,
        "portal_months": coordinator.client.months,
        "consumption": [
            {
                "key": item.key,
                "unit": item.unit,
                "rooms": len(item.rooms),
                "meters": len(item.meters),
                "has_share": item.share is not None,
                "meters_with_reading": sum(m.reading is not None for m in item.meters),
                "months": {
                    total.month: {
                        "has_value": total.value is not None,
                        "has_reference": total.month in item.reference,
                        "status": sorted(
                            {
                                value.status
                                for series in item.rooms.values()
                                for value in series
                                if value.month == total.month and value.status
                            }
                        ),
                    }
                    for total in item.totals()
                },
            }
            for item in coordinator.data or []  # None after a failed setup
        ],
    }
