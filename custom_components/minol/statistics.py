"""Import monthly values as long-term statistics for the energy dashboard.

Sensors cannot do this: they would book a month on the day it was fetched.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    statistics_during_period,
)
from homeassistant.const import UnitOfEnergy, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify

from .const import DOMAIN
from .models import Consumption, MonthlyValue

# Not Home Assistant's: changing that would add every month a second time.
TIME_ZONE = ZoneInfo("Europe/Berlin")

# Minol's unit -> unit and unit class in Home Assistant
UNITS = {
    "KWH": (UnitOfEnergy.KILO_WATT_HOUR, "energy"),
    "M3": (UnitOfVolume.CUBIC_METERS, "volume"),
}
NAMES = {
    "de": {
        "heating_energy": "Heizung",
        "hot_water_energy": "Warmwasser Energie",
        "hot_water_volume": "Warmwasser",
        "cold_water_volume": "Kaltwasser",
    },
    "en": {
        "heating_energy": "Heating",
        "hot_water_energy": "Hot water energy",
        "hot_water_volume": "Hot water",
        "cold_water_volume": "Cold water",
    },
}


async def async_import_statistics(
    hass: HomeAssistant, title: str, user_number: str, data: list[Consumption]
) -> None:
    names = NAMES["de" if hass.config.language.startswith("de") else "en"]
    for item in data:
        statistic_id = f"{DOMAIN}:{user_number}_{item.key}"
        name = f"{title} {names.get(item.key, item.key)}"
        await _async_import(hass, statistic_id, name, item.unit, item.totals())
        if len(item.rooms) > 1:  # a single room equals the total
            for room, months in item.rooms.items():
                room_id = f"{statistic_id}_{slugify(room)}"
                await _async_import(hass, room_id, f"{name} {room}", item.unit, months)


async def _async_import(
    hass: HomeAssistant, statistic_id: str, name: str, unit: str, months: list[MonthlyValue]
) -> None:
    # Keep months the portal no longer offers, overwrite those it corrected.
    values = await _async_known_values(hass, statistic_id)
    for month in months:
        if month.value is None:
            continue
        start = _month_start(month.month)
        # A room is missing, so a lower sum is no correction.
        if month.partial and start in values and month.value <= values[start]:
            continue
        values[start] = month.value
    if not values:
        return

    total = 0.0
    rows = []
    for start in sorted(values):
        total = round(total + values[start], 3)
        rows.append(StatisticData(start=start, state=values[start], sum=total))

    ha_unit, unit_class = UNITS.get(unit, (unit, None))
    async_add_external_statistics(
        hass,
        StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=name,
            source=DOMAIN,
            statistic_id=statistic_id,
            unit_class=unit_class,
            unit_of_measurement=ha_unit,
        ),
        rows,
    )


async def _async_known_values(hass: HomeAssistant, statistic_id: str) -> dict[datetime, float]:
    known = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        dt_util.utc_from_timestamp(0),
        None,
        {statistic_id},
        "hour",
        None,
        {"state"},
    )
    return {
        dt_util.utc_from_timestamp(row["start"]): row["state"]
        for row in known.get(statistic_id, [])
        if row["state"] is not None
    }


def _month_start(month: str) -> datetime:
    return dt_util.as_utc(datetime(int(month[:4]), int(month[4:]), 1, tzinfo=TIME_ZONE))
