"""Consumption data, independent of where it was fetched from."""

from dataclasses import dataclass, field
from enum import StrEnum


MEASURES = {"KWH": "energy", "M3": "volume"}


class Kind(StrEnum):
    HEATING = "heating"
    HOT_WATER = "hot_water"
    COLD_WATER = "cold_water"


@dataclass(frozen=True)
class Tenant:
    """A flat the account may read."""

    user_number: str = field(repr=False)
    label: str = field(repr=False)


@dataclass(frozen=True)
class MonthlyValue:
    month: str  # YYYYMM
    value: float | None  # None: Minol has no value. Never treat this as 0.
    # "E": contains calculated substitutes, "F": radio transmission incomplete, "B": both
    status: str | None
    # Sum without a room that has values in other months
    partial: bool = False

    @property
    def provisional(self) -> bool:
        return self.status is not None


@dataclass(frozen=True)
class Meter:
    number: str
    room: str
    # As shown on the device: m³ for water, dimensionless for heat cost allocators.
    reading: float | None
    status: str | None
    # Weighs heat cost allocator units by radiator. Already included in the kWh values.
    factor: float | None = None


@dataclass(frozen=True)
class PropertyShare:
    """Consumption of the flat and of the property in the latest month."""

    month: str  # YYYYMM
    own: float | None
    # What the portal calls LG. Its percentages treat this as the property without the flat.
    rest: float | None

    @property
    def percent(self) -> float | None:
        """Like in the portal's pie chart."""
        if self.own is None or self.rest is None or self.own + self.rest <= 0:
            return None
        return round(self.own / (self.own + self.rest) * 100, 1)


@dataclass(frozen=True)
class Consumption:
    kind: Kind
    unit: str  # as delivered, e.g. "KWH" or "M3"
    rooms: dict[str, list[MonthlyValue]]  # "" if the portal has no room breakdown
    meters: list[Meter]
    # Minol's comparison value per month (YYYYMM)
    reference: dict[str, float] = field(default_factory=dict)
    share: PropertyShare | None = None

    @property
    def key(self) -> str:
        """Stable identifier, e.g. hot_water_energy."""
        return f"{self.kind}_{MEASURES.get(self.unit, 'units')}"

    def totals(self) -> list[MonthlyValue]:
        """Sum of all rooms per month. Rooms without a value are left out."""
        months: dict[str, list[MonthlyValue]] = {}
        for series in self.rooms.values():
            for item in series:
                months.setdefault(item.month, []).append(item)
        known = [
            {item.month for item in series if item.value is not None}
            for series in self.rooms.values()
        ]
        result = []
        for month, items in sorted(months.items()):
            values = [item.value for item in items if item.value is not None]
            status = next((item.status for item in items if item.status), None)
            total = round(sum(values), 3) if values else None
            partial = any(room and month not in room for room in known)
            result.append(MonthlyValue(month, total, status, partial))
        return result
