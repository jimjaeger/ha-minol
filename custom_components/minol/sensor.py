"""Sensors for the latest month, for meter readings and for the state of the data.

The consumption sensors deliberately have no state class. Minol reports months in arrears, so Home
Assistant would book them in the wrong month; see statistics.py instead.
"""

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfVolume
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import MinolConfigEntry, MinolCoordinator
from .entity import MinolEntity
from .models import Consumption, Kind, Meter, MonthlyValue, PropertyShare
from .portal import PORTAL
from .units import get_unit

# The coordinator fetches for all sensors at once.
PARALLEL_UPDATES = 0

# Minol's status -> attribute value with a translation
STATUS = {
    None: "complete",
    "E": "substitute",
    "F": "incomplete",
    "B": "substitute_and_incomplete",
}


def month_attributes(value: MonthlyValue) -> dict[str, Any]:
    return {
        "month": f"{value.month[:4]}-{value.month[4:]}",
        "status": STATUS.get(value.status, value.status),
        "provisional": value.provisional,
    }


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MinolConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    known: set[str | None] = set()

    @callback
    def add_new() -> None:
        """Add sensors, also for rooms and meters that appear later."""
        entities: list[MinolSensor] = [
            ReportMonthSensor(coordinator),
            LastFetchSensor(coordinator),
        ]
        for item in coordinator.data:
            entities.append(MonthSensor(coordinator, item, None))
            for room in filter(None, item.rooms):
                # A single room without a device of its own would only repeat the total.
                if len(item.rooms) > 1 or room_meter(item, room):
                    entities.append(MonthSensor(coordinator, item, room))
            if item.reference:
                entities.append(ComparisonSensor(coordinator, item))
            if item.share:
                entities.append(ShareSensor(coordinator, item.kind))
            # Removed meters stay in the portal's list without a reading.
            for meter in item.meters:
                if meter.reading is None:
                    continue
                entities.append(ReadingSensor(coordinator, item.kind, meter))
                if item.kind is Kind.HEATING and meter.factor is not None:
                    entities.append(FactorSensor(coordinator, item.kind, meter))
        new = []
        for entity in entities:
            if entity.unique_id not in known:
                known.add(entity.unique_id)
                new.append(entity)
        async_add_entities(new)

    add_new()
    entry.async_on_unload(coordinator.async_add_listener(add_new))


def room_meter(item: Consumption, room: str) -> Meter | None:
    """The meter that alone makes up the consumption of a room."""
    meters = [m for m in item.meters if m.room == room and m.reading is not None]
    return meters[0] if len(meters) == 1 else None


def meter_device(coordinator: MinolCoordinator, kind: Kind, meter: Meter) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, f"{coordinator.user_number}_{meter.number}")},
        translation_key=f"meter_{kind}",
        translation_placeholders={"room": meter.room},
        manufacturer="Minol",
        serial_number=meter.number,
    )


class MinolSensor(MinolEntity, SensorEntity):
    """Base of all sensors."""


class FlatSensor(MinolSensor):
    """Sensor of the whole flat."""

    def __init__(self, coordinator: MinolCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.user_number}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.user_number)},
            name="Minol",
            manufacturer="Minol",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=PORTAL,
        )


class MonthSensor(FlatSensor):
    """Consumption in the latest month the portal offers.

    A room's consumption belongs to the device of its meter, if there is just one.
    """

    def __init__(self, coordinator: MinolCoordinator, item: Consumption, room: str | None) -> None:
        super().__init__(coordinator, item.key)
        self._key = item.key
        self._room = room
        if room is not None:
            self._attr_unique_id = f"{coordinator.user_number}_{item.key}_{room}"
            if meter := room_meter(item, room):
                self._attr_translation_key = f"{item.key}_meter"
                self._attr_device_info = meter_device(coordinator, item.kind, meter)
            else:
                self._attr_translation_key = f"{item.key}_room"
                self._attr_translation_placeholders = {"room": room}
        unit = get_unit(item.unit)
        self._attr_device_class = unit.device_class
        self._attr_native_unit_of_measurement = unit.name
        self._attr_suggested_display_precision = unit.precision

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
        return month_attributes(self._latest) if self._latest else None


class ComparisonSensor(FlatSensor):
    """How far the latest month is above (+) or below (-) Minol's comparison value."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 0

    def __init__(self, coordinator: MinolCoordinator, item: Consumption) -> None:
        super().__init__(coordinator, f"{item.key}_comparison")
        self._key = item.key

    @property
    def _latest(self) -> tuple[MonthlyValue, float | None] | None:
        for item in self.coordinator.data:
            if item.key == self._key and (totals := item.totals()):
                return totals[-1], item.reference.get(totals[-1].month)
        return None

    @property
    def native_value(self) -> float | None:
        if (latest := self._latest) is None:
            return None
        own, reference = latest
        if own.value is None or own.partial or not reference:
            return None
        return round((own.value / reference - 1) * 100, 1)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if (latest := self._latest) is None:
            return None
        own, reference = latest
        return month_attributes(own) | {"reference": reference}


class ShareSensor(FlatSensor):
    """The flat's share of the property's consumption in the latest month."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: MinolCoordinator, kind: Kind) -> None:
        super().__init__(coordinator, f"{kind}_share")
        self._kind = kind

    @property
    def _share(self) -> PropertyShare | None:
        for item in self.coordinator.data:
            if item.kind is self._kind and item.share:
                return item.share
        return None

    @property
    def native_value(self) -> float | None:
        return self._share.percent if self._share else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if (share := self._share) is None:
            return None
        return {"month": f"{share.month[:4]}-{share.month[4:]}", "property": share.rest}


class ReportMonthSensor(FlatSensor):
    """Latest month with at least one value."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: MinolCoordinator) -> None:
        super().__init__(coordinator, "report_month")

    @property
    def native_value(self) -> str | None:
        months = [
            total.month
            for item in self.coordinator.data
            for total in item.totals()
            if total.value is not None
        ]
        return f"{max(months)[:4]}-{max(months)[4:]}" if months else None


class LastFetchSensor(FlatSensor):
    """Time of the last successful fetch."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: MinolCoordinator) -> None:
        super().__init__(coordinator, "last_fetch")

    @property
    def available(self) -> bool:
        return True  # most useful when fetching fails

    @property
    def native_value(self) -> datetime | None:
        return self.coordinator.last_fetch


class MeterSensor(MinolSensor):
    """Sensor of one meter. A replaced meter becomes a new device."""

    def __init__(self, coordinator: MinolCoordinator, kind: Kind, meter: Meter) -> None:
        super().__init__(coordinator)
        self._number = meter.number
        self._attr_device_info = meter_device(coordinator, kind, meter)

    @property
    def _meter(self) -> Meter | None:
        for item in self.coordinator.data:
            for meter in item.meters:
                if meter.number == self._number:
                    return meter
        return None


class ReadingSensor(MeterSensor):
    """Latest reading."""

    _attr_translation_key = "reading"

    def __init__(self, coordinator: MinolCoordinator, kind: Kind, meter: Meter) -> None:
        super().__init__(coordinator, kind, meter)
        self._attr_unique_id = f"{coordinator.user_number}_meter_{meter.number}"
        if kind is not Kind.HEATING:  # heat cost allocators count dimensionless units
            self._attr_device_class = SensorDeviceClass.WATER
            self._attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS

    @property
    def native_value(self) -> float | None:
        return self._meter.reading if self._meter else None


class FactorSensor(MeterSensor):
    """Factor of a heat cost allocator, for checking the annual bill. Rarely needed."""

    _attr_translation_key = "factor"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: MinolCoordinator, kind: Kind, meter: Meter) -> None:
        super().__init__(coordinator, kind, meter)
        self._attr_unique_id = f"{coordinator.user_number}_meter_{meter.number}_factor"

    @property
    def native_value(self) -> float | None:
        return self._meter.factor if self._meter else None
