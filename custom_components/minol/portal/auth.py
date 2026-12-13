"""Portal login: SAP portal -> Azure B2C -> SAML assertion back to SAP.

The sequence was worked out with the help of the MIT-licensed projects
andyblenk/ha-minol-verbrauchsanzeige and BastiOfBerlin/minol.

Portions Copyright (c) 2026 Andreas Blenk, MIT License.
"""

import json
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlencode

from yarl import URL

from ..errors import MinolAuthError, MinolConnectionError, MinolProtocolError
from .http import REDIRECTS, PortalHttp, Reply, join_url


class _FormParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.forms: list[tuple[str, dict[str, str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "form":
            self.forms.append((attributes.get("action") or "", {}))
        elif tag == "input" and self.forms and (name := attributes.get("name")):
            self.forms[-1][1][name] = attributes.get("value") or ""


def parse_forms(html: str) -> list[tuple[str, dict[str, str]]]:
    parser = _FormParser()
    parser.feed(html)
    return parser.forms


@dataclass(frozen=True)
class LoginPage:
    csrf: str
    transaction: str
    tenant: str
    api: str
    login_field: str

    @property
    def policy(self) -> str:
        return self.tenant.rsplit("/", 1)[-1]


def parse_login_page(html: str) -> LoginPage:
    settings_start = re.search(r"\bSETTINGS\s*=\s*", html)
    login_field = re.search(r'"ID"\s*:\s*"(signInName|logonIdentifier|email)"', html)
    try:
        if settings_start is None or login_field is None:
            raise ValueError
        settings, _ = json.JSONDecoder().raw_decode(html, settings_start.end())
        return LoginPage(
            csrf=settings["csrf"],
            transaction=settings["transId"],
            tenant=settings["hosts"]["tenant"],
            api=settings["api"],
            login_field=login_field.group(1),
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        raise MinolProtocolError("Login page has an unexpected format") from None


async def open_login(http: PortalHttp) -> Reply:
    """Start the login. Needs no credentials."""
    await http.get(f"{http.portal}/?redirect2=true")
    query = urlencode({"logonTargetUrl": f"{http.portal}/", "saml2idp": "B2C-Minol-Tenant"})
    reply = await http.get(f"{http.portal}/minol.com~kundenportal~login~saml/?{query}")
    if reply.status != 200:
        raise MinolProtocolError(f"Login page answered HTTP {reply.status}")
    return reply


async def login(http: PortalHttp, page: LoginPage, email: str, password: str) -> None:
    """Log in. Afterwards the session's cookie jar holds the SAP ticket."""
    base = http.identity + page.tenant

    reply = await http.request(
        "POST",
        f"{base}/SelfAsserted?" + urlencode({"tx": page.transaction, "p": page.policy}),
        data={"request_type": "RESPONSE", page.login_field: email, "password": password},
        headers={
            "X-CSRF-TOKEN": page.csrf,
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json",
            "Origin": http.identity,
        },
    )
    try:
        status = str(json.loads(reply.text)["status"])
    except (KeyError, TypeError, ValueError):
        raise MinolProtocolError(f"Unexpected login answer (HTTP {reply.status})") from None
    if status == "429" or status.startswith("5"):
        # Temporary on Minol's side, so it must not look like a wrong password.
        raise MinolConnectionError(f"Login service reported status {status}")
    if status != "200":
        raise MinolAuthError("E-mail or password rejected")

    reply = await http.get(
        f"{base}/api/{page.api}/confirmed?"
        + urlencode(
            {
                "rememberMe": "false",
                "csrf_token": page.csrf,
                "tx": page.transaction,
                "p": page.policy,
            }
        )
    )
    if not any("SAMLResponse" in fields for _, fields in parse_forms(reply.text)):
        raise MinolProtocolError("No SAML response after login; log in with a browser once")

    # SAP chains several self-submitting forms until it issues its ticket.
    for _ in range(4):
        forms = parse_forms(reply.text)
        if not forms:
            break
        action, fields = forms[0]
        target = join_url(reply.url, action)
        if not http.on_portal(target):
            raise MinolProtocolError("Login form points to an unexpected host")
        reply = await http.request("POST", target, data=fields)
        if reply.status in REDIRECTS and reply.location:
            reply = await http.get(join_url(target, reply.location))
        if "MYSAPSSO2" in http.session.cookie_jar.filter_cookies(URL(http.portal)):
            return
    raise MinolProtocolError("Portal did not issue a session")
