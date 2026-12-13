"""Portal client against a fake portal. All data is made up."""

import asyncio
import json

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from custom_components.minol.errors import (
    MinolAuthError,
    MinolConnectionError,
    MinolProtocolError,
)
from custom_components.minol.models import Kind, PropertyShare
from custom_components.minol.portal import PortalClient
from custom_components.minol.portal.client import (
    EM_DATA,
    parse_consumption,
    parse_reference,
    parse_shares,
)
from custom_components.minol.portal.http import PortalHttp, join_url

TENANT = "/tenant/POLICY"


def point(month, name, value, status=None):
    return {"categoryInt": month, "keyFigure": name, "value": value, "valueStatus": status}


def meter(number="A1", room="Bathroom", unit="KWH", reading=12.0, count=2, status=None):
    return {
        "gerNr": number, "raum": room, "unit": unit, "ablesung": reading,
        "anzValues": count, "valueStatus": status,
    }  # fmt: skip


def dashboard(kind="HEIZUNG", own=1.0, rest=99.0, month="12.2025"):
    return {
        "keyFigure": kind,
        "data1": [{"categoryInt": "1PREV", "category": ""},
                  {"categoryInt": "CURR", "category": month}],
        "data2_2": [{"categoryInt": "NE", "value": own}, {"categoryInt": "LG", "value": rest}],
    }  # fmt: skip


class FakePortal:
    """SAP portal and identity provider on two local ports."""

    def __init__(self):
        self.logins = 0
        self.requests = []
        self.valid_ticket = None
        self.login_status = "200"
        self.acs = None  # overrides the target of the SAML form
        self.always_expired = False
        self.broken_reference = False
        self.dashboard = {"dashboard": [dashboard(), dashboard("WARMWASSER", 5.0, 95.0)]}
        self.dashboard_status = 200
        self.month = "202512"
        self.expired_status = 200  # how an expired session is answered
        self.redirect_to_ticket = False
        self.answers = {}  # name of an EM_DATA call -> function returning the response

    async def __aenter__(self):
        portal, identity = web.Application(), web.Application()
        portal.router.add_get("/", self.start)
        portal.router.add_get("/minol.com~kundenportal~login~saml/", self.to_identity)
        portal.router.add_post("/saml2/sp/acs", self.assertion)
        portal.router.add_post("/second", self.ticket)
        portal.router.add_get("/second", self.ticket)
        portal.router.add_route("*", EM_DATA + "/{name}", self.data)
        identity.router.add_get("/login", self.login_page)
        identity.router.add_post(TENANT + "/SelfAsserted", self.credentials)
        identity.router.add_get(TENANT + "/api/Combined/confirmed", self.confirmed)
        self.servers = TestServer(portal), TestServer(identity)
        for server in self.servers:
            await server.start_server()
        self.portal, self.identity = (str(s.make_url("")).rstrip("/") for s in self.servers)
        return self

    async def __aexit__(self, *_):
        for server in self.servers:
            await server.close()

    async def start(self, request):
        return web.Response(text="start")

    async def to_identity(self, request):
        # Not HTTPFound: that would normalise the URL.
        location = f"{self.identity}/login?SAMLRequest=a%2Fb%3D"
        return web.Response(status=302, headers={"Location": location})

    async def login_page(self, request):
        assert "SAMLRequest=a%2Fb%3D" in request.raw_path
        settings = {"csrf": "c+/=", "transId": "StateProperties=x", "api": "Combined",
                    "hosts": {"tenant": TENANT}}  # fmt: skip
        return web.Response(
            text=f'<script>var SETTINGS = {json.dumps(settings)}; var A={{"ID":"signInName"}}</script>',
            content_type="text/html",
        )

    async def credentials(self, request):
        self.logins += 1
        form = await request.post()
        assert form["signInName"] == "me@example.com" and form["password"] == "p&ss+"
        assert request.headers["X-CSRF-TOKEN"] == "c+/="
        assert dict(request.query) == {"tx": "StateProperties=x", "p": "POLICY"}
        return web.json_response({"status": self.login_status})

    async def confirmed(self, request):
        assert request.query["csrf_token"] == "c+/="
        action = self.acs or f"{self.portal}/saml2/sp/acs"
        return web.Response(
            text=f'<form action="{action}"><input name="SAMLResponse" value="a&#x2B;b"></form>',
            content_type="text/html",
        )

    async def assertion(self, request):
        assert (await request.post())["SAMLResponse"] == "a+b"
        if self.redirect_to_ticket:
            return web.Response(status=303, headers={"Location": "/second"})
        return web.Response(
            text='<form action="/second"><input name="x" value="1"></form>',
            content_type="text/html",
        )

    async def ticket(self, request):
        self.valid_ticket = f"t{self.logins}"
        response = web.Response(text="ok")
        response.set_cookie("MYSAPSSO2", self.valid_ticket)
        return response

    async def data(self, request):
        if self.always_expired or request.cookies.get("MYSAPSSO2") != self.valid_ticket:
            if self.expired_status == 200:
                return web.Response(text="<html>login</html>", content_type="text/html")
            return web.Response(status=self.expired_status, headers={"Location": "/"})
        name = request.match_info["name"]
        if name in self.answers:
            return self.answers[name]()
        if name == "getUserTenants":
            return web.json_response([{"userNumber": "000000000001", "addrStreet": "Street"}])
        body = await request.json()
        self.requests.append((name, body))
        if name == "getLayerInfo":
            return web.json_response({
                "periods": [{"type": "CALMONTH", "key": self.month},
                            {"type": "CALMONTH", "key": "202601"},
                            {"type": "CALYEAR", "key": "2026"}],
                "views": [{"key": k} for k in ("dashboard", "100EH", "100EHRAUM", "200RAUM")],
            })  # fmt: skip
        if body.get("dlgKey") == "dashboard":
            return web.json_response(self.dashboard, status=self.dashboard_status)
        if body["refObject"] != "NOREF" and self.broken_reference:
            return web.json_response({"oops": 1})
        return web.json_response({
            "table": [meter(unit="KWH" if body["valuesInKWH"] else "M3")],
            "chart": [point("202512", "Bathroom", 1.5), point("202512", "REF", 3.0)],
        })  # fmt: skip


def with_client(portal, test):
    async def run():
        async with portal:
            jar = aiohttp.CookieJar(unsafe=True, quote_cookie=False)  # unsafe: IP addresses
            async with aiohttp.ClientSession(cookie_jar=jar) as session:
                await test(
                    PortalClient(
                        session, "me@example.com", "p&ss+",
                        portal=portal.portal, identity=portal.identity,
                    )
                )  # fmt: skip

    asyncio.run(run())


def test_login_and_fetch():
    portal = FakePortal()

    async def test(client):
        (tenant,) = await client.tenants()
        assert tenant.label == "Street"
        result = await client.consumption(tenant.user_number)
        assert [(c.kind, c.unit) for c in result] == [
            (Kind.HEATING, "KWH"), (Kind.HOT_WATER, "KWH"), (Kind.HOT_WATER, "M3"),
        ]  # fmt: skip
        # The fake portal has no view with comparison values for hot water.
        assert [c.reference for c in result] == [{"202512": 3.0}, {}, {}]
        assert [c.share and c.share.percent for c in result] == [1.0, 5.0, None]
        assert client.months == ["202512", "202601"]
        assert "100EH" in client.views

    with_client(portal, test)
    assert portal.logins == 1
    name, body = portal.requests[1]
    assert name == "readData"
    assert body["dlgKey"] == "100EHRAUM"
    assert (body["timelineStart"], body["timelineEndTxt"]) == ("202512", "01.2026")
    (reference, shares) = [body for _, body in portal.requests if body["refObject"] == "DIN_AVG"]
    assert (shares["dlgKey"], shares["dashBoardKey"]) == ("dashboard", "MO")
    assert (reference["dlgKey"], reference["valuesInKWH"]) == ("100EH", True)


def test_broken_comparison_does_not_block_consumption():
    portal = FakePortal()
    portal.broken_reference = True

    async def test(client):
        result = await client.consumption("000000000001")
        assert len(result) == 3
        assert not any(c.reference for c in result)
        assert result[0].rooms["Bathroom"][0].value == 1.5

    with_client(portal, test)


@pytest.mark.parametrize(("status", "answer"), [(200, {"oops": 1}), (500, {}), (503, {})])
def test_broken_dashboard_does_not_block_consumption(status, answer):
    portal = FakePortal()
    portal.dashboard_status, portal.dashboard = status, answer

    async def test(client):
        result = await client.consumption("000000000001")
        assert [c.share for c in result] == [None, None, None]
        assert result[0].rooms["Bathroom"][0].value == 1.5

    with_client(portal, test)


def test_shares():
    data = {"dashboard": [dashboard(), dashboard("KALTWASSER", None, 2.0), dashboard("OTHER")]}
    assert parse_shares(data) == {
        Kind.HEATING: PropertyShare("202512", 1.0, 99.0),
        Kind.COLD_WATER: PropertyShare("202512", None, 2.0),
    }
    assert parse_shares({"dashboard": []}) == {}


@pytest.mark.parametrize(
    ("own", "rest", "percent"),
    [(1.913, 53.098, 3.5), (0, 10.0, 0.0), (None, 1.0, None), (1.0, None, None), (0, 0, None)],
)
def test_share_in_percent(own, rest, percent):
    assert PropertyShare("202512", own, rest).percent == percent


@pytest.mark.parametrize(
    "data",
    [
        None,
        [],
        {"dashboard": None},
        {"dashboard": [dashboard(own="1,5")]},
        {"dashboard": [dashboard(month="2025")]},
        {"dashboard": [dashboard() | {"data1": []}]},
    ],
)
def test_unexpected_dashboard(data):
    with pytest.raises(MinolProtocolError):
        parse_shares(data)


def test_comparison_values():
    data = {
        "table": [meter(unit="KWH")],
        "chart": [point("202601", "REF", 3.0), point("202602", "REF", None),
                  point("202601", "HEIZUNG", 1.0)],
    }  # fmt: skip
    assert parse_reference("KWH", data) == {"202601": 3.0}
    assert parse_reference("M3", data) == {}
    assert parse_reference("KWH", {"table": [], "chart": []}) == {}


@pytest.mark.parametrize("status", [200, 302, 401])
def test_expired_session_logs_in_again(status):
    portal = FakePortal()
    portal.expired_status = status

    async def test(client):
        await client.tenants()
        portal.valid_ticket = "other"
        await client.tenants()

    with_client(portal, test)
    assert portal.logins == 2


def test_permanently_rejected_session_stops():
    portal = FakePortal()
    portal.always_expired = True

    async def test(client):
        with pytest.raises(MinolProtocolError):
            await client.tenants()
        assert client.password_sent

    with_client(portal, test)
    assert portal.logins == 1  # another login would not help


def test_unreadable_login_page_sends_no_password():
    portal = FakePortal()

    async def login_page(request):
        return web.Response(text="maintenance", content_type="text/html")

    portal.login_page = login_page

    async def test(client):
        with pytest.raises(MinolProtocolError):
            await client.tenants()
        assert not client.password_sent

    with_client(portal, test)
    assert portal.logins == 0


def test_wrong_password_is_not_retried():
    portal = FakePortal()
    portal.login_status = "400"

    async def test(client):
        with pytest.raises(MinolAuthError):
            await client.tenants()

    with_client(portal, test)
    assert portal.logins == 1


@pytest.mark.parametrize("status", ["429", "500"])
def test_temporary_login_problem_is_not_a_wrong_password(status):
    portal = FakePortal()
    portal.login_status = status

    async def test(client):
        with pytest.raises(MinolConnectionError):
            await client.tenants()

    with_client(portal, test)


def test_saml_response_is_not_sent_elsewhere():
    portal = FakePortal()
    portal.acs = "https://evil.example/acs"

    async def test(client):
        with pytest.raises(MinolProtocolError):
            await client.tenants()

    with_client(portal, test)


@pytest.mark.parametrize(
    "url",
    [
        "https://evil.example/", "http://webservices.minol.com/", "/relative",
        "https://webservices.minol.com:abc/", "https://[bad/",
    ],  # fmt: skip
)
def test_only_known_hosts(url):
    with pytest.raises(MinolProtocolError):
        asyncio.run(PortalHttp(None).request("GET", url))


def test_explicit_default_port_is_the_same_host():
    assert PortalHttp(None).on_portal("https://webservices.minol.com:443/x")


def test_missing_and_provisional_values():
    data = {
        "table": [meter("OLD", reading=0, count=0, status="F"), meter("NEW")],
        "chart": [
            point("202602", "Bathroom", 3.0, "E"),
            point("202601", "Bathroom", None, "F"),
            point("202603", "Bathroom", 0),
            point("202603", "REF", 99.0),
        ],
    }
    result = parse_consumption(Kind.HOT_WATER, "200RAUM", data)
    assert list(result.rooms) == ["Bathroom"]
    missing, estimated, zero = result.rooms["Bathroom"]
    assert missing.month == "202601" and missing.value is None
    assert estimated.value == 3.0 and estimated.provisional
    assert zero.value == 0 and not zero.provisional
    assert [(m.number, m.reading) for m in result.meters] == [("OLD", None), ("NEW", 12.0)]


def test_factor():
    table = [meter("A") | {"bewertung": 2.228}, meter("B") | {"bewertung": 0}, meter("C")]
    result = parse_consumption(Kind.HEATING, "100EHRAUM", {"table": table, "chart": []})
    assert [m.factor for m in result.meters] == [2.228, None, None]


def test_rooms_of_the_same_name_are_added_up():
    data = {
        "table": [meter()],
        "chart": [point("202601", "Room", 1.0), point("202601", "Room", 2.0, "E"),
                  point("202602", "Room", 4.0), point("202602", "Room", None, "F")],
    }  # fmt: skip
    january, february = parse_consumption(Kind.HEATING, "100EHRAUM", data).rooms["Room"]
    assert (january.value, january.status) == (3.0, "E")
    assert (february.value, february.status) == (4.0, "F")


def test_view_without_rooms():
    data = {"table": [meter()], "chart": [point("202601", "HEIZUNG", 1.0)]}
    assert list(parse_consumption(Kind.HEATING, "100EH", data).rooms) == [""]


@pytest.mark.parametrize("data", [None, [], {}, {"table": [{}], "chart": []}])
def test_unexpected_data(data):
    with pytest.raises(MinolProtocolError):
        parse_consumption(Kind.HEATING, "100EH", data)


@pytest.mark.parametrize("value", ["1,5", True, float("nan"), [], {}])
def test_values_must_be_numbers(value):
    chart = [point("202601", "Bathroom", value)]
    with pytest.raises(MinolProtocolError):
        parse_consumption(Kind.HEATING, "100EHRAUM", {"table": [meter()], "chart": chart})
    with pytest.raises(MinolProtocolError):
        parse_reference("KWH", {"table": [meter()], "chart": [point("202601", "REF", value)]})
    for field in ("ablesung", "bewertung"):
        with pytest.raises(MinolProtocolError):
            parse_consumption(
                Kind.HEATING, "100EHRAUM", {"table": [meter() | {field: value}], "chart": []}
            )


@pytest.mark.parametrize("month", ["202613", "202600", "2026", "", 202601, None])
def test_months_must_be_valid(month):
    chart = [point(month, "Bathroom", 1.0)]
    with pytest.raises(MinolProtocolError):
        parse_consumption(Kind.HEATING, "100EHRAUM", {"table": [meter()], "chart": chart})
    with pytest.raises(MinolProtocolError):
        parse_reference("KWH", {"table": [meter()], "chart": [point(month, "REF", 1.0)]})


@pytest.mark.parametrize("field", ["gerNr", "raum", "unit", "valueStatus"])
def test_names_must_be_text(field):
    with pytest.raises(MinolProtocolError):
        parse_consumption(Kind.HEATING, "100EH", {"table": [meter() | {field: 5}], "chart": []})


def test_meter_without_room():
    data = {"table": [meter(room=None)], "chart": []}
    assert parse_consumption(Kind.HEATING, "100EH", data).meters[0].room == ""


def test_unexpected_period():
    portal = FakePortal()
    portal.month = 202512

    async def test(client):
        with pytest.raises(MinolProtocolError):
            await client.consumption("000000000001")

    with_client(portal, test)


def test_invalid_redirect():
    with pytest.raises(MinolProtocolError):
        join_url("https://webservices.minol.com/", "https://[bad/")


def test_redirect_after_login_form():
    portal = FakePortal()
    portal.redirect_to_ticket = True

    async def test(client):
        assert len(await client.tenants()) == 1

    with_client(portal, test)


def fails(portal, error=MinolProtocolError, call=lambda client: client.tenants()):
    async def test(client):
        with pytest.raises(error):
            await call(client)

    with_client(portal, test)


def test_login_page_missing():
    portal = FakePortal()

    async def to_identity(request):
        return web.Response(status=404)

    portal.to_identity = to_identity
    fails(portal)
    assert portal.logins == 0


def test_login_answer_is_not_json():
    portal = FakePortal()

    async def credentials(request):
        return web.Response(text="maintenance")

    portal.credentials = credentials
    fails(portal)


def test_no_saml_response_after_login():
    portal = FakePortal()

    async def confirmed(request):
        return web.Response(text="<html>please confirm</html>", content_type="text/html")

    portal.confirmed = confirmed
    fails(portal)


def test_no_session_after_login():
    portal = FakePortal()

    async def assertion(request):
        return web.Response(text="no form", content_type="text/html")

    portal.assertion = assertion
    fails(portal)


def test_redirect_loop():
    portal = FakePortal()

    async def start(request):
        return web.Response(status=302, headers={"Location": "/"})

    portal.start = start
    fails(portal)


def test_portal_unreachable():
    async def run():
        async with aiohttp.ClientSession() as session:
            http = PortalHttp(session, portal="http://127.0.0.1:1")
            with pytest.raises(MinolConnectionError) as error:
                await http.get("http://127.0.0.1:1/")
            assert "127.0.0.1" not in str(error.value)  # may contain login tokens

    asyncio.run(run())


@pytest.mark.parametrize(
    ("name", "answer"),
    [
        ("getUserTenants", lambda: web.json_response([{"addrStreet": "Street"}])),
        ("getUserTenants", lambda: web.Response(status=404)),
        ("getUserTenants", lambda: web.Response(text="no json", content_type="text/plain")),
    ],
)
def test_unexpected_tenants(name, answer):
    portal = FakePortal()
    portal.answers[name] = answer
    fails(portal)


def test_unexpected_layer_info():
    portal = FakePortal()
    portal.answers["getLayerInfo"] = lambda: web.json_response({"oops": 1})
    fails(portal, call=lambda client: client.consumption("000000000001"))


def test_no_months():
    portal = FakePortal()
    portal.answers["getLayerInfo"] = lambda: web.json_response({"periods": [], "views": []})

    async def test(client):
        assert await client.consumption("000000000001") == []

    with_client(portal, test)


def test_kind_without_meters_is_skipped():
    portal = FakePortal()
    portal.answers["readData"] = lambda: web.json_response({"table": [], "chart": []})

    async def test(client):
        assert await client.consumption("000000000001") == []

    with_client(portal, test)
