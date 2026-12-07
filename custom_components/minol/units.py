"""Minol's units in Home Assistant."""

from dataclasses import dataclass

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import UnitOfEnergy, UnitOfVolume


@dataclass(frozen=True)
class Unit:
    name: str
    statistics_class: str | None = None
    device_class: SensorDeviceClass | None = None
    precision: int = 2


UNITS = {
    "KWH": Unit(UnitOfEnergy.KILO_WATT_HOUR, "energy", SensorDeviceClass.ENERGY, precision=1),
    "M3": Unit(UnitOfVolume.CUBIC_METERS, "volume", SensorDeviceClass.WATER),
}


def get_unit(unit: str) -> Unit:
    """Unknown units are shown as delivered."""
    return UNITS.get(unit) or Unit(unit)
