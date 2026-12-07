"""Test login and data retrieval at the Minol portal. Stores nothing.

uv run scripts/portal_check.py              asks for e-mail and password
uv run scripts/portal_check.py --no-login   only checks whether the login page is readable

Instead of being asked, set the environment variables MINOL_EMAIL and MINOL_PASSWORD.
"""

import asyncio
import getpass
import os
import sys
from pathlib import Path

import aiohttp

sys.path.insert(0, str(Path(__file__).parents[1]))

from custom_components.minol.errors import MinolError  # noqa: E402
from custom_components.minol.portal import PortalClient, create_cookie_jar  # noqa: E402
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


def main() -> int:
    try:
        if "--no-login" in sys.argv:
            asyncio.run(check_login_page())
        else:
            email = os.environ.get("MINOL_EMAIL") or input("E-mail: ").strip()
            password = os.environ.get("MINOL_PASSWORD") or getpass.getpass("Password: ")
            asyncio.run(check_data(email, password))
    except MinolError as err:
        print(f"Failed: {type(err).__name__}: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
