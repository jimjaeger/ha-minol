"""Import monthly values as long-term statistics, mainly for the energy dashboard.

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
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify
from homeassistant.util.unit_conversion import UnitlessRatioConverter

from .const import DOMAIN
from .models import Consumption, MonthlyValue, PropertyShare
from .units import get_unit

# Not Home Assistant's: changing that would add every month a second time.
TIME_ZONE = ZoneInfo("Europe/Berlin")

NAMES = {
    "de": {
        "heating_energy": "Heizung",
        "hot_water_energy": "Warmwasser Energie",
        "hot_water_volume": "Warmwasser",
        "cold_water_volume": "Kaltwasser",
        "heating_share": "Heizung Anteil an Liegenschaft",
        "hot_water_share": "Warmwasser Anteil an Liegenschaft",
        "cold_water_share": "Kaltwasser Anteil an Liegenschaft",
    },
    "en": {
        "heating_energy": "Heating",
        "hot_water_energy": "Hot water energy",
        "hot_water_volume": "Hot water",
        "cold_water_volume": "Cold water",
        "heating_share": "Heating share of property",
        "hot_water_share": "Hot water share of property",
        "cold_water_share": "Cold water share of property",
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
        if item.share:
            key = f"{item.kind}_share"
            _import_share(hass, f"{DOMAIN}:{user_number}_{key}", f"{title} {names[key]}", item.share)


def _import_share(hass: HomeAssistant, statistic_id: str, name: str, share: PropertyShare) -> None:
    """Add the latest month. The portal has no earlier ones, so they can only be collected."""
    percent = share.percent
    if percent is None:
        return
    async_add_external_statistics(
        hass,
        StatisticMetaData(
            mean_type=StatisticMeanType.ARITHMETIC,
            has_sum=False,
            name=name,
            source=DOMAIN,
            statistic_id=statistic_id,
            unit_class=UnitlessRatioConverter.UNIT_CLASS,
            unit_of_measurement=PERCENTAGE,
        ),
        [
            StatisticData(
                start=_month_start(share.month), mean=percent, min=percent, max=percent
            )
        ],
    )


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

    ha_unit = get_unit(unit)
    async_add_external_statistics(
        hass,
        StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=name,
            source=DOMAIN,
            statistic_id=statistic_id,
            unit_class=ha_unit.statistics_class,
            unit_of_measurement=ha_unit.name,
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
