"""Test login and data retrieval at the Minol portal. Stores nothing.

uv run scripts/portal_check.py              asks for e-mail and password
uv run scripts/portal_check.py --no-login   only checks whether the login page is readable
uv run scripts/portal_check.py --dashboard  shows how the portal's dashboard view is structured.
                                            Masks texts and IDs, but shows consumption values
uv run scripts/portal_check.py --shares     tests whether shares of past months are available

Instead of being asked, set the environment variables MINOL_EMAIL and MINOL_PASSWORD.
"""

import asyncio
import getpass
import os
import re
import sys
from pathlib import Path
from typing import Any

import aiohttp

sys.path.insert(0, str(Path(__file__).parents[1]))

from custom_components.minol.errors import MinolError  # noqa: E402
from custom_components.minol.portal import PortalClient, create_cookie_jar  # noqa: E402
from custom_components.minol.portal.client import parse_shares  # noqa: E402
from custom_components.minol.portal.auth import open_login, parse_login_page  # noqa: E402
from custom_components.minol.portal.http import PortalHttp  # noqa: E402


async def check_login_page() -> None:
    async with aiohttp.ClientSession(cookie_jar=create_cookie_jar()) as session:
        page = parse_login_page((await open_login(PortalHttp(session))).text)
        cookies = {cookie.key.split("|")[0] for cookie in session.cookie_jar}
    print(f"Login page readable: {page.policy}, field {page.login_field}")
    print(f"Cookies: {', '.join(sorted(cookies))}")


async def check_data(email: str, password: str) -> None:
    async with aiohttp.ClientSession(cookie_jar=create_cookie_jar()) as session:
        client = PortalClient(session, email, password)
        tenants = await client.tenants()
        print(f"Login successful, {len(tenants)} flat(s)")
        for tenant in tenants:
            for item in await client.consumption(tenant.user_number):
                print(f"\n{item.kind} [{item.unit}], {len(item.meters)} meter(s)")
                for room, values in item.rooms.items():
                    months = "  ".join(
                        f"{v.month[4:]}/{v.month[2:4]}: "
                        f"{'-' if v.value is None else v.value}{v.status or ''}"
                        for v in values
                    )
                    print(f"  {room or 'total'}: {months}")
                if item.reference:
                    months = "  ".join(
                        f"{month[4:]}/{month[2:4]}: {value}"
                        for month, value in sorted(item.reference.items())
                    )
                    print(f"  Comparison value: {months}")


# Texts that are safe to show: months and codes of the portal. Anything else may be personal.
SAFE_TEXT = re.compile(
    r"|LG|NE|REF|MO|CURR|1PREV|[0-9]{1,3} %|20[0-9]{2}|KWH|M3|EH|PE|ABS|[EFBUX]|CALMONTH|CALYEAR|CALQUARTER|DEFAULT|NOREF|DIN_AVG|UPPER_LEVEL"
    r"|HEIZUNG|WARMWASSER|KALTWASSER|dashboard|tableau|[1-3]00[A-Z]{0,8}"
    r"|20[0-9]{2}(0[1-9]|1[0-2])|(0[1-9]|1[0-2])\.20[0-9]{2}",
)
ID_KEY = re.compile(r"(num|nr|number|id|plz|postal)$", re.IGNORECASE)
MAX_ROWS = 12


def outline(value: Any, key: str = "", indent: str = "  ") -> list[str]:
    """Describe an answer without texts and IDs."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,30}|\[[0-9]+\]|", key):
        key = "<key>"
    if isinstance(value, dict | list):
        pairs = (
            [(f"[{i}]", item) for i, item in enumerate(value[:MAX_ROWS])]
            if isinstance(value, list)
            else list(value.items())
        )
        lines = [f"{indent}{key}: {type(value).__name__} with {len(value)} item(s)"]
        for name, item in pairs:
            lines += outline(item, name, indent + "  ")
        return lines
    if isinstance(value, str):
        shown = repr(value) if SAFE_TEXT.fullmatch(value) else f"<text, {len(value)} characters>"
    elif isinstance(value, int | float) and not isinstance(value, bool):
        shown = "<number>" if ID_KEY.search(key) or abs(value) >= 1e7 else repr(value)
    else:
        shown = repr(value)
    return [f"{indent}{key}: {shown}"]


async def open_dashboard(client: PortalClient) -> tuple[dict, dict, list[str]]:
    """Return the basic request, what the portal offers, and the months."""
    tenants = await client.tenants()
    if not tenants:
        raise MinolError("The account has no flats")
    selection = {
        "userNum": tenants[0].user_number,
        "layer": "NE",
        "scale": "CALMONTH",
        "chartRefUnit": "ABS",
        "refObject": "DIN_AVG",
        "consType": "HEIZUNG",
        "dashBoardKey": "MO",
        "valuesInKWH": True,
    }
    info = await client._call("POST", "getLayerInfo", selection)
    months = sorted(p["key"] for p in info["periods"] if p["type"] == "CALMONTH")
    if not months:
        raise MinolError("The portal offers no months")
    return selection, info, months


async def read_dashboard(
    client: PortalClient, selection: dict, start: str, end: str, dashboard: str = "MO"
) -> Any:
    period = {
        "timelineStart": start,
        "timelineStartTxt": f"{start[4:]}.{start[:4]}",
        "timelineEnd": end,
        "timelineEndTxt": f"{end[4:]}.{end[:4]}",
    }
    return await client._call(
        "POST",
        "readData",
        selection | period | {"dlgKey": "dashboard", "dashBoardKey": dashboard},
    )


async def check_dashboard(email: str, password: str) -> None:
    async with aiohttp.ClientSession(cookie_jar=create_cookie_jar()) as session:
        client = PortalClient(session, email, password)
        selection, info, months = await open_dashboard(client)
        print("Offered views:")
        print("\n".join(outline(info["views"], "views")))
        for dashboard in ("MO", "PE"):
            print(f"\nDashboard {months[0]} to {months[-1]}, {dashboard}:")
            data = await read_dashboard(client, selection, months[0], months[-1], dashboard)
            print("\n".join(outline(data, "answer")))


async def check_shares(email: str, password: str) -> None:
    """Ask for every month and show which month the portal really answers with."""
    async with aiohttp.ClientSession(cookie_jar=create_cookie_jar()) as session:
        client = PortalClient(session, email, password)
        selection, _, months = await open_dashboard(client)
        # Which part of the period might select the month is unknown, so try both.
        for title, first in (("Period ends with the month", months[0]), ("Only the month", None)):
            print(f"\n{title}:")
            hits = 0
            for month in reversed(months):
                asked = f"  {month[4:]}.{month[:4]}"
                try:
                    data = await read_dashboard(client, selection, first or month, month)
                    shares = parse_shares(data)
                except MinolError as err:
                    print(f"{asked}: failed, {type(err).__name__}: {err}")
                    continue
                if not shares:
                    print(f"{asked}: no shares")
                    continue
                hit = all(share.month == month for share in shares.values())
                hits += hit
                print(f"{asked}: {'ok' if hit else 'WRONG MONTH'}")
                for kind, share in shares.items():
                    answered = f"{share.month[4:]}.{share.month[:4]}"
                    print(
                        f"    {kind}: {answered}, flat {share.own}, property {share.rest}, "
                        f"share {share.percent} %"
                    )
            print(f"  -> {hits} of {len(months)} months available")


def main() -> int:
    try:
        if "--no-login" in sys.argv:
            asyncio.run(check_login_page())
        else:
            email = os.environ.get("MINOL_EMAIL") or input("E-mail: ").strip()
            password = os.environ.get("MINOL_PASSWORD") or getpass.getpass("Password: ")
            checks = {"--dashboard": check_dashboard, "--shares": check_shares}
            check = next((checks[arg] for arg in sys.argv if arg in checks), check_data)
            asyncio.run(check(email, password))
    except MinolError as err:
        print(f"Failed: {type(err).__name__}: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
