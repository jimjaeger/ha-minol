"""Read consumption data from the portal."""

import json
import logging
import math
import re
from dataclasses import dataclass, replace
from typing import Any

import aiohttp

from ..errors import MinolConnectionError, MinolProtocolError
from ..models import Consumption, Kind, Meter, MonthlyValue, PropertyShare, Tenant
from .auth import login, open_login, parse_login_page
from .http import IDENTITY, PORTAL, REDIRECTS, PortalHttp

_LOGGER = logging.getLogger(__name__)

EM_DATA = "/minol.com~kundenportal~em~web/rest/EMData"

# Parameters of a portal query
type Selection = dict[str, str | bool]


@dataclass(frozen=True)
class Query:
    """What to ask the portal for."""

    cons_type: str
    # Preferred view first; accounts differ in which ones they offer.
    views: tuple[str, ...]
    # Comparison values: which one to ask for, and the views that offer it.
    reference: str
    reference_views: tuple[str, ...]


QUERIES = {
    Kind.HEATING: Query(
        "HEIZUNG", ("100EHRAUM", "100KWHRAUM", "100EH", "100KWH"), "DIN_AVG", ("100EH", "100KWH")
    ),
    Kind.HOT_WATER: Query("WARMWASSER", ("200RAUM", "200"), "DIN_AVG", ("200",)),
    Kind.COLD_WATER: Query("KALTWASSER", ("300RAUM", "300"), "UPPER_LEVEL", ("300",)),
}


class _SessionExpired(Exception):
    pass


def create_cookie_jar() -> aiohttp.CookieJar:
    """Cookie jar for the portal. Quoting would corrupt the login cookies."""
    return aiohttp.CookieJar(quote_cookie=False)


class PortalClient:
    """Needs a session of its own: logging in clears all cookies."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        email: str,
        password: str,
        *,
        portal: str = PORTAL,
        identity: str = IDENTITY,
    ) -> None:
        self._http = PortalHttp(session, portal, identity)
        self._email = email
        self._password = password
        self._logged_in = False
        # Set with every login attempt. The caller may reset it.
        self.password_sent = False
        # What the portal offered last, for diagnostics
        self.views: list[str] = []
        self.months: list[str] = []

    async def tenants(self) -> list[Tenant]:
        rows = await self._call("GET", "getUserTenants")
        try:
            return [
                Tenant(
                    _text(row["userNumber"]),
                    f"{row.get('addrStreet') or ''} {row.get('addrHouseNum') or ''}".strip(),
                )
                for row in rows
            ]
        except (AttributeError, KeyError, TypeError):
            raise MinolProtocolError("Unexpected tenant list") from None

    async def consumption(self, user_number: str) -> list[Consumption]:
        """Return every month the portal offers.

        Hot water appears twice: as energy (KWH) and as volume (M3).
        """
        selection: Selection = {
            "userNum": user_number,
            "layer": "NE",
            "scale": "CALMONTH",
            "chartRefUnit": "ABS",
            "refObject": "DEFAULT",
            "consType": "HEIZUNG",
            "dashBoardKey": "PE",
            "valuesInKWH": True,
        }
        info = await self._call("POST", "getLayerInfo", selection)
        try:
            months = [_month(p["key"]) for p in info["periods"] if p["type"] == "CALMONTH"]
            offered = {_text(view["key"]) for view in info["views"]}
        except (KeyError, TypeError):
            raise MinolProtocolError("Unexpected layer info") from None
        self.views, self.months = sorted(offered), sorted(months)
        if not months:
            return []

        start, end = min(months), max(months)
        selection |= {
            "refObject": "NOREF",
            "timelineStart": start,
            "timelineStartTxt": f"{start[4:]}.{start[:4]}",
            "timelineEnd": end,
            "timelineEndTxt": f"{end[4:]}.{end[:4]}",
        }
        result = []
        for kind, query in QUERIES.items():
            view = next((key for key in query.views if key in offered), None)
            if view is None:
                continue
            for in_kwh in (True, False) if kind is Kind.HOT_WATER else (kind is Kind.HEATING,):
                data = await self._call(
                    "POST",
                    "readData",
                    selection
                    | {"consType": query.cons_type, "dlgKey": view, "valuesInKWH": in_kwh},
                )
                parsed = parse_consumption(kind, view, data)
                if parsed is None:
                    continue
                # Water volume is compared for cold water only, hot water as energy.
                if not (kind is Kind.HOT_WATER and not in_kwh):
                    reference = await self._reference(
                        kind, parsed.unit, offered, selection | {"consType": query.cons_type}
                    )
                    parsed = replace(parsed, reference=reference)
                result.append(parsed)
        shares = await self._shares(selection) if "dashboard" in offered else {}
        # Hot water is shared as energy only, otherwise its sensor would exist twice.
        return [
            item
            if item.kind is Kind.HOT_WATER and item.unit != "KWH"
            else replace(item, share=shares.get(item.kind))
            for item in result
        ]

    async def _shares(self, selection: Selection) -> dict[Kind, PropertyShare]:
        """Shares of the property. A nice extra, so problems must not block the consumption."""
        try:
            data = await self._call(
                "POST",
                "readData",
                # MO: latest month, PE: year
                selection | {"dlgKey": "dashboard", "dashBoardKey": "MO", "refObject": "DIN_AVG"},
            )
            return parse_shares(data)
        except (MinolConnectionError, MinolProtocolError) as err:
            _LOGGER.warning("No shares of the property: %s", err)
            return {}

    async def _reference(
        self, kind: Kind, unit: str, offered: set[str], selection: Selection
    ) -> dict[str, float]:
        """Comparison values. A nice extra, so problems must not block the consumption."""
        query = QUERIES[kind]
        view = next((key for key in query.reference_views if key in offered), None)
        if view is None:
            return {}
        try:
            data = await self._call(
                "POST", "readData", selection | {"dlgKey": view, "refObject": query.reference}
            )
            return parse_reference(unit, data)
        except MinolProtocolError as err:
            _LOGGER.warning("No comparison values for %s: %s", kind, err)
            return {}

    async def _log_in(self) -> None:
        self._http.session.cookie_jar.clear()
        page = parse_login_page((await open_login(self._http)).text)
        self.password_sent = True
        await login(self._http, page, self._email, self._password)
        self._logged_in = True

    async def _call(self, method: str, name: str, body: Selection | None = None) -> Any:
        for _ in range(2):
            fresh = not self._logged_in
            if fresh:
                await self._log_in()
            try:
                return await self._call_once(method, name, body)
            except _SessionExpired:
                self._logged_in = False
                if fresh:  # another login would not help
                    break
        raise MinolProtocolError("Portal rejected a fresh session")

    async def _call_once(self, method: str, name: str, body: Selection | None) -> Any:
        reply = await self._http.request(
            method,
            f"{self._http.portal}{EM_DATA}/{name}",
            json=body,
            headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"},
        )
        # An expired session yields a redirect or an HTML login page with status 200.
        if reply.status == 401 or reply.status in REDIRECTS:
            raise _SessionExpired
        if reply.status == 200 and reply.content_type == "text/html":
            raise _SessionExpired
        if reply.status != 200:
            raise MinolProtocolError(f"{name} answered HTTP {reply.status}")
        try:
            return json.loads(reply.text)
        except ValueError:
            raise MinolProtocolError(f"{name} did not return JSON") from None


# The messages must not contain the value, which may be personal.


def _number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise MinolProtocolError("Expected a number")
    return value


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise MinolProtocolError("Expected text")
    return value


def _optional_text(value: Any) -> str | None:
    return _text(value) if value else None


def _month(value: Any) -> str:
    if not re.fullmatch(r"20[0-9]{2}(0[1-9]|1[0-2])", _text(value)):
        raise MinolProtocolError("Expected a month")
    return str(value)


def parse_reference(unit: str, data: Any) -> dict[str, float]:
    """Comparison values per month. Empty if they are in another unit."""
    try:
        if not data["table"] or data["table"][0]["unit"] != unit:
            return {}
        return {
            _month(point["categoryInt"]): value
            for point in data["chart"]
            if point["keyFigure"] == "REF" and (value := _number(point["value"])) is not None
        }
    except (KeyError, TypeError):
        raise MinolProtocolError("Unexpected comparison data") from None


def parse_shares(data: Any) -> dict[Kind, PropertyShare]:
    """Parse the dashboard. It claims KWH even for cold water, which is in m³."""
    kinds = {query.cons_type: kind for kind, query in QUERIES.items()}
    result = {}
    try:
        for item in data["dashboard"]:
            kind = kinds.get(item["keyFigure"])
            values = {p["categoryInt"]: _number(p["value"]) for p in item["data2_2"]}
            if kind is None or not {"NE", "LG"} <= values.keys():
                continue
            (current,) = (p["category"] for p in item["data1"] if p["categoryInt"] == "CURR")
            month, _, year = _text(current).partition(".")
            result[kind] = PropertyShare(_month(year + month), values["NE"], values["LG"])
    except (KeyError, TypeError, ValueError):
        raise MinolProtocolError("Unexpected dashboard data") from None
    return result


def parse_consumption(kind: Kind, view: str, data: Any) -> Consumption | None:
    """Parse a readData answer. None if it contains no meters."""
    try:
        table, chart = data["table"], data["chart"]
        if not table:
            return None
        rooms: dict[str, dict[str, MonthlyValue]] = {}
        for point in chart:
            if point["keyFigure"] == "REF":  # comparison value, not own consumption
                continue
            room = _text(point["keyFigure"]) if view.endswith("RAUM") else ""
            month, value = _month(point["categoryInt"]), _number(point["value"])
            status = _optional_text(point.get("valueStatus"))
            months = rooms.setdefault(room, {})
            if (other := months.get(month)) is not None:  # two rooms of the same name
                if value is None:
                    value = other.value
                elif other.value is not None:
                    value += other.value
                status = status or other.status
            months[month] = MonthlyValue(month, value, status)
        return Consumption(
            kind=kind,
            unit=_text(table[0]["unit"]),
            rooms={room: [m[key] for key in sorted(m)] for room, m in rooms.items()},
            meters=[
                Meter(
                    number=_text(row["gerNr"]),
                    room=_text(row["raum"] or ""),
                    # Meters without any value report 0, which is not a real reading.
                    reading=_number(row["ablesung"]) if row["anzValues"] else None,
                    status=_optional_text(row.get("valueStatus")),
                    factor=_number(row.get("bewertung")) or None,  # 0 if the meter has no values
                )
                for row in table
            ],
        )
    except (AttributeError, KeyError, TypeError):
        raise MinolProtocolError("Unexpected consumption data") from None
