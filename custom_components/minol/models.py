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
    status: str | None  # Seen: "E" (probably estimated) and "F" (missing or faulty)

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


@dataclass(frozen=True)
class Consumption:
    kind: Kind
    unit: str  # as delivered, e.g. "KWH" or "M3"
    rooms: dict[str, list[MonthlyValue]]  # "" if the portal has no room breakdown
    meters: list[Meter]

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
        result = []
        for month, items in sorted(months.items()):
            values = [item.value for item in items if item.value is not None]
            status = next((item.status for item in items if item.status), None)
            result.append(
                MonthlyValue(month, round(sum(values), 3) if values else None, status)
            )
        return result
