"""Sensors for the latest month and for meter readings.

They deliberately have no state class. Minol reports months in arrears, so Home
Assistant would book them in the wrong month; see statistics.py instead.
"""

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import MinolConfigEntry, MinolCoordinator
from .models import Consumption, Kind, Meter, MonthlyValue
from .statistics import UNITS

DEVICE_CLASSES = {"KWH": SensorDeviceClass.ENERGY, "M3": SensorDeviceClass.WATER}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MinolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def add_new() -> None:
        """Add sensors, also for rooms and meters that appear later."""
        entities: list[MinolSensor] = []
        for item in coordinator.data:
            entities.append(MonthSensor(coordinator, item, None))
            entities.extend(MonthSensor(coordinator, item, room) for room in item.rooms if room)
            # Removed meters stay in the portal's list without a reading.
            entities.extend(
                MeterSensor(coordinator, item.kind, meter)
                for meter in item.meters
                if meter.reading is not None
            )
        new = []
        for entity in entities:
            if entity.unique_id not in known:
                known.add(entity.unique_id)
                new.append(entity)
        async_add_entities(new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


class MinolSensor(CoordinatorEntity[MinolCoordinator], SensorEntity):
    _attr_has_entity_name = True


class MonthSensor(MinolSensor):
    """Consumption in the latest month the portal offers."""

    def __init__(self, coordinator: MinolCoordinator, item: Consumption, room: str | None) -> None:
        super().__init__(coordinator)
        self._key = item.key
        self._room = room
        self._attr_unique_id = f"{coordinator.user_number}_{item.key}"
        self._attr_translation_key = item.key
        if room is not None:
            self._attr_unique_id += f"_{room}"
            self._attr_translation_key += "_room"
            self._attr_translation_placeholders = {"room": room}
        self._attr_device_class = DEVICE_CLASSES.get(item.unit)
        self._attr_native_unit_of_measurement = UNITS.get(item.unit, (item.unit, None))[0]
        self._attr_suggested_display_precision = 1 if item.unit == "KWH" else 2
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.user_number)},
            name="Minol",
            manufacturer="Minol",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def _latest(self) -> MonthlyValue | None:
        for item in self.coordinator.data:
            if item.key == self._key:
                series = item.totals() if self._room is None else item.rooms.get(self._room)
                return series[-1] if series else None
        return None

    @property
    def native_value(self) -> float | None:
        return self._latest.value if self._latest else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if (latest := self._latest) is None:
            return None
        return {
            "month": f"{latest.month[:4]}-{latest.month[4:]}",
            "provisional": latest.provisional,
            "status": latest.status,
        }


class MeterSensor(MinolSensor):
    """Latest reading of one meter. A replaced meter becomes a new device."""

    _attr_translation_key = "reading"

    def __init__(self, coordinator: MinolCoordinator, kind: Kind, meter: Meter) -> None:
        super().__init__(coordinator)
        self._number = meter.number
        self._attr_unique_id = f"{coordinator.user_number}_meter_{meter.number}"
        if kind is not Kind.HEATING:  # heat cost allocators count dimensionless units
            self._attr_device_class = SensorDeviceClass.WATER
            self._attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{coordinator.user_number}_{meter.number}")},
            translation_key=f"meter_{kind}",
            translation_placeholders={"room": meter.room},
            manufacturer="Minol",
            serial_number=meter.number,
        )

    @property
    def native_value(self) -> float | None:
        for item in self.coordinator.data:
            for meter in item.meters:
                if meter.number == self._number:
                    return meter.reading
        return None
