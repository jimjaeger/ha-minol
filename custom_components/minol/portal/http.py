"""HTTP access restricted to the portal and its identity provider."""

from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urljoin

import aiohttp
from yarl import URL

from ..errors import MinolConnectionError, MinolProtocolError

PORTAL = "https://webservices.minol.com"
IDENTITY = "https://minolauth.b2clogin.com"
REDIRECTS = {301, 302, 303, 307, 308}
TIMEOUT = aiohttp.ClientTimeout(total=90)


@dataclass(frozen=True)
class Reply:
    status: int
    url: str
    content_type: str
    location: str | None
    text: str


def same_origin(first: str, second: str) -> bool:
    """Compare origins. Minol redirects to URLs with an explicit port 443."""
    try:
        a, b = URL(first, encoded=True), URL(second, encoded=True)
        return (a.scheme, a.host, a.port) == (b.scheme, b.host, b.port)
    except ValueError:
        return False


def join_url(base: str, target: str) -> str:
    try:
        return urljoin(base, target)
    except ValueError:
        raise MinolProtocolError("Invalid URL in login flow") from None


class PortalHttp:
    def __init__(
        self, session: aiohttp.ClientSession, portal: str = PORTAL, identity: str = IDENTITY
    ) -> None:
        self.session = session
        self.portal = portal
        self.identity = identity

    def on_portal(self, url: str) -> bool:
        return same_origin(url, self.portal)

    async def request(
        self,
        method: str,
        url: str,
        *,
        data: Mapping[str, str] | None = None,
        json: Mapping[str, object] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Reply:
        """Send one request without following redirects."""
        if not (self.on_portal(url) or same_origin(url, self.identity)):
            raise MinolProtocolError("Unexpected host in login flow")
        try:
            async with self.session.request(
                method,
                # Already encoded: re-encoding could invalidate the SAMLRequest parameter.
                URL(url, encoded=True),
                allow_redirects=False,
                timeout=TIMEOUT,
                data=data,
                json=json,
                headers=headers,
            ) as response:
                text = await response.text(errors="replace")
        except (aiohttp.ClientError, TimeoutError) as err:
            # The message may contain URLs with login tokens, so keep only the type.
            raise MinolConnectionError(f"Request failed: {type(err).__name__}") from None
        if response.status == 429 or response.status >= 500:
            raise MinolConnectionError(f"Server answered HTTP {response.status}")
        return Reply(
            response.status, url, response.content_type, response.headers.get("Location"), text
        )

    async def get(self, url: str) -> Reply:
        """GET, following redirects between the allowed hosts."""
        for _ in range(10):
            reply = await self.request("GET", url)
            if reply.status not in REDIRECTS or not reply.location:
                return reply
            url = join_url(url, reply.location)
        raise MinolProtocolError("Too many redirects")
