"""Integration inside a real Home Assistant, with a fake client. All data is made up."""

import json
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import list_statistic_ids, statistics_during_period
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    SOURCE_USER,
    ConfigEntryState,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.minol import async_remove_config_entry_device
from custom_components.minol.const import DOMAIN
from custom_components.minol.diagnostics import async_get_config_entry_diagnostics
from custom_components.minol.errors import (
    MinolAuthError,
    MinolConnectionError,
    MinolProtocolError,
)
from custom_components.minol.models import (
    Consumption,
    Kind,
    Meter,
    MonthlyValue,
    PropertyShare,
    Tenant,
)

NUMBER = "000000000001"
LOGIN = {"email": "me@example.com", "password": "old"}
HEATING_ID = f"minol:{NUMBER}_heating_energy"


def heating(bath, kitchen):
    """Months given as (month, value, status)."""
    return Consumption(
        Kind.HEATING,
        "KWH",
        {"Bathroom": [MonthlyValue(*m) for m in bath], "Kitchen": [MonthlyValue(*m) for m in kitchen]},
        [Meter("H1", "Bathroom", 12.0, None)],
    )


HEATING = heating(
    [("202604", 10.0, None), ("202605", None, "F"), ("202606", 5.0, "E")],
    [("202604", 1.5, None), ("202605", None, "F"), ("202606", 0, None)],
)
WATER_METERS = [Meter("W0", "Kitchen", None, "F"), Meter("W1", "Kitchen", 6.2, None)]
HOT_KWH = Consumption(
    Kind.HOT_WATER, "KWH", {"Kitchen": [MonthlyValue("202606", 50.0, None)]}, WATER_METERS
)
HOT_M3 = replace(HOT_KWH, unit="M3", rooms={"Kitchen": [MonthlyValue("202606", 0.8, None)]})


@pytest.fixture(autouse=True)
async def prepare(recorder_mock, enable_custom_integrations, hass):
    hass.config.language = "en"
    await hass.config.async_set_time_zone("Europe/Berlin")


@pytest.fixture
def client():
    with patch("custom_components.minol.coordinator.PortalClient") as cls:
        mock = cls.return_value
        mock.tenants = AsyncMock(return_value=[Tenant(NUMBER, "Street 1")])
        mock.consumption = AsyncMock(return_value=[HEATING, HOT_KWH, HOT_M3])
        mock.views, mock.months = ["100EH"], ["202606"]
        yield mock


async def set_up(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Minol Street 1",
        unique_id=NUMBER,
        data={**LOGIN, "user_number": NUMBER},
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def refresh(hass, entry):
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def statistics(hass, statistic_id, period, kinds):
    await async_wait_recording_done(hass)
    result = await get_instance(hass).async_add_executor_job(
        statistics_during_period,
        hass,
        dt_util.utc_from_timestamp(0),
        None,
        {statistic_id},
        period,
        None,
        kinds,
    )
    return result.get(statistic_id, [])


async def rows(hass, statistic_id=HEATING_ID):
    return [
        (
            dt_util.as_local(dt_util.utc_from_timestamp(row["start"])).isoformat()[:13],
            row["state"],
            row["sum"],
        )
        for row in await statistics(hass, statistic_id, "hour", {"state", "sum"})
    ]


def state(hass, unique_id):
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, unique_id)
    return entity_id and hass.states.get(entity_id)


def device_name(hass, state):
    device_id = er.async_get(hass).async_get(state.entity_id).device_id
    return dr.async_get(hass).async_get(device_id).name


async def test_sensors(hass, client, caplog):
    entry = await set_up(hass)
    assert entry.state is ConfigEntryState.LOADED

    total = state(hass, f"{NUMBER}_heating_energy")
    assert float(total.state) == 5.0
    assert total.name == "Minol Heating last month"
    assert total.attributes["month"] == "2026-06"
    assert total.attributes["provisional"] is True
    assert total.attributes["status"] == "substitute"
    assert "state_class" not in total.attributes

    kitchen = state(hass, f"{NUMBER}_heating_energy_Kitchen")
    assert float(kitchen.state) == 0
    assert kitchen.name == "Minol Heating Kitchen last month"
    assert kitchen.attributes["provisional"] is False
    assert kitchen.attributes["status"] == "complete"

    bath = state(hass, f"{NUMBER}_heating_energy_Bathroom")
    assert bath.name == "Heat cost allocator Bathroom Consumption last month"
    assert device_name(hass, bath) == "Heat cost allocator Bathroom"
    assert device_name(hass, kitchen) == device_name(hass, total) == "Minol"  # no meter

    energy = state(hass, f"{NUMBER}_hot_water_energy_Kitchen")
    volume = state(hass, f"{NUMBER}_hot_water_volume_Kitchen")
    assert energy.name == "Hot water meter Kitchen Energy last month"
    assert volume.name == "Hot water meter Kitchen Consumption last month"
    assert device_name(hass, energy) == device_name(hass, volume) == "Hot water meter Kitchen"

    reading = state(hass, f"{NUMBER}_meter_W1")
    assert reading.state == "6.2"
    assert reading.name == "Hot water meter Kitchen Reading"
    assert reading.attributes["unit_of_measurement"] == "m³"
    assert "unit_of_measurement" not in state(hass, f"{NUMBER}_meter_H1").attributes

    # Hot water is delivered twice but has one working meter; W0 has no reading.
    assert state(hass, f"{NUMBER}_meter_W0") is None
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert len(devices) == 3
    complaints = [
        record.getMessage()
        for record in caplog.records
        if record.levelname in ("WARNING", "ERROR")
        and record.name != "asyncio"
        and "minol" in record.getMessage()
    ]
    # Home Assistant always points out custom integrations.
    assert [c for c in complaints if "has not been tested" not in c] == []

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_missing_latest_month_is_unknown(hass, client):
    client.consumption.return_value = [
        heating([("202606", 1.0, None), ("202607", None, "F")], [("202606", 1.0, None)])
    ]
    await set_up(hass)
    assert state(hass, f"{NUMBER}_heating_energy_Bathroom").state == "unknown"


async def test_replaced_meter_is_added_later(hass, client):
    entry = await set_up(hass)
    client.consumption.return_value = [replace(HEATING, meters=[Meter("H2", "Bathroom", 1.0, None)])]
    await refresh(hass, entry)
    assert state(hass, f"{NUMBER}_meter_H2").state == "1.0"
    assert state(hass, f"{NUMBER}_meter_H1").state == "unknown"


async def test_statistics_are_booked_in_their_month(hass, client):
    await set_up(hass)
    # No row for May, which has no value.
    assert await rows(hass) == [("2026-04-01T00", 11.5, 11.5), ("2026-06-01T00", 5.0, 16.5)]
    assert await rows(hass, f"minol:{NUMBER}_hot_water_volume") == [("2026-06-01T00", 0.8, 0.8)]


async def test_first_month_counts_in_monthly_view(hass, client):
    """What the energy dashboard asks for."""
    await set_up(hass)
    result = await statistics(hass, HEATING_ID, "month", {"change"})
    assert [row["change"] for row in result] == [11.5, 5.0]


async def test_correction_changes_later_sums(hass, client):
    entry = await set_up(hass)
    await rows(hass)
    client.consumption.return_value = [
        heating([("202604", 8.0, None), ("202605", 2.0, None), ("202606", 5.0, None)], [])
    ]
    await refresh(hass, entry)
    assert await rows(hass) == [
        ("2026-04-01T00", 8.0, 8.0),
        ("2026-05-01T00", 2.0, 10.0),
        ("2026-06-01T00", 5.0, 15.0),
    ]


async def test_months_dropped_by_the_portal_are_kept(hass, client):
    entry = await set_up(hass)
    await rows(hass)
    client.consumption.return_value = [heating([("202606", None, "F"), ("202607", 3.0, None)], [])]
    await refresh(hass, entry)
    assert await rows(hass) == [
        ("2026-04-01T00", 11.5, 11.5),
        ("2026-06-01T00", 5.0, 16.5),
        ("2026-07-01T00", 3.0, 19.5),
    ]


async def test_repeated_refresh_changes_nothing(hass, client):
    entry = await set_up(hass)
    before = await rows(hass)
    await refresh(hass, entry)
    assert await rows(hass) == before


@pytest.mark.parametrize("error", [MinolConnectionError("x"), MinolProtocolError("x")])
async def test_temporary_error_retries(hass, client, error):
    client.consumption.side_effect = error
    assert (await set_up(hass)).state is ConfigEntryState.SETUP_RETRY


async def test_rejected_password_asks_again(hass, client):
    client.consumption.side_effect = MinolAuthError("x")
    entry = await set_up(hass)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == SOURCE_REAUTH

    client.consumption.side_effect = None
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {"password": "new"})
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.data["password"] == "new"
    assert entry.state is ConfigEntryState.LOADED


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (MinolAuthError("x"), "invalid_auth"),
        (MinolConnectionError("x"), "cannot_connect"),
        (MinolProtocolError("x"), "unexpected_answer"),
    ],
)
async def test_reauth_error_then_success(hass, client, error, key):
    entry = await set_up(hass)
    result = await entry.start_reauth_flow(hass)
    client.tenants.side_effect = error
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"password": "new"})
    assert result["errors"] == {"base": key}
    assert entry.data["password"] == "old"

    client.tenants.side_effect = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"password": "new"})
    await hass.async_block_till_done()
    assert result["reason"] == "reauth_successful"
    assert entry.data["password"] == "new"


async def start(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    return await hass.config_entries.flow.async_configure(result["flow_id"], LOGIN)


async def test_flow_one_flat(hass, client):
    result = await start(hass)
    assert result["type"] == "create_entry"
    assert result["title"] == "Minol Street 1"
    assert result["data"] == {**LOGIN, "user_number": NUMBER}
    await hass.async_block_till_done()
    assert (await start(hass))["reason"] == "already_configured"


async def test_flow_several_flats(hass, client):
    client.tenants.return_value = [Tenant(NUMBER, "Street 1"), Tenant("000000000002", "Street 2")]
    result = await start(hass)
    assert result["step_id"] == "flat"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"user_number": "000000000002"}
    )
    assert result["title"] == "Minol Street 2"
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (MinolAuthError("x"), "invalid_auth"),
        (MinolConnectionError("x"), "cannot_connect"),
        (MinolProtocolError("x"), "unexpected_answer"),
    ],
)
async def test_flow_error_then_success(hass, client, error, key):
    client.tenants.side_effect = error
    result = await start(hass)
    assert result["errors"] == {"base": key}
    client.tenants.side_effect = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], LOGIN)
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()


async def test_flow_no_flat(hass, client):
    client.tenants.return_value = []
    result = await start(hass)
    assert result["errors"] == {"base": "no_flat"}
    client.tenants.return_value = [Tenant(NUMBER, "Street 1")]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], LOGIN)
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()


async def test_flow_flat_already_configured(hass, client):
    await set_up(hass)
    client.tenants.return_value = [Tenant(NUMBER, "Street 1"), Tenant("000000000002", "Street 2")]
    result = await start(hass)
    assert result["step_id"] == "flat"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"user_number": NUMBER}
    )
    assert result["type"] == "abort"
    assert result["reason"] == "already_configured"


def comparison(hass):
    return state(hass, f"{NUMBER}_heating_energy_comparison")


async def test_comparison(hass, client):
    client.consumption.return_value = [replace(HEATING, reference={"202604": 1.0, "202606": 20.0})]
    await set_up(hass)
    assert float(comparison(hass).state) == -75.0
    assert comparison(hass).name == "Minol Heating compared to standard"
    assert comparison(hass).attributes["unit_of_measurement"] == "%"
    assert comparison(hass).attributes["month"] == "2026-06"
    assert comparison(hass).attributes["reference"] == 20.0
    assert comparison(hass).attributes["provisional"] is True


@pytest.mark.parametrize("reference", [{"202604": 1.0}, {"202606": 0}])
async def test_comparison_unknown(hass, client, reference):
    client.consumption.return_value = [replace(HEATING, reference=reference)]
    await set_up(hass)
    assert comparison(hass).state == "unknown"


async def test_comparison_without_own_value(hass, client):
    data = heating([("202606", None, "F")], [])
    client.consumption.return_value = [replace(data, reference={"202606": 20.0})]
    await set_up(hass)
    assert comparison(hass).state == "unknown"


async def test_comparison_not_offered_then_lost(hass, client):
    entry = await set_up(hass)
    assert comparison(hass) is None
    client.consumption.return_value = [replace(HEATING, reference={"202606": 4.0})]
    await refresh(hass, entry)
    assert float(comparison(hass).state) == 25.0
    client.consumption.return_value = [HEATING]
    await refresh(hass, entry)
    assert comparison(hass).state == "unknown"


async def test_share_of_property(hass, client):
    entry = await set_up(hass)
    assert state(hass, f"{NUMBER}_heating_share") is None
    share = PropertyShare("202606", 5.0, 120.0)
    client.consumption.return_value = [replace(HEATING, share=share)]
    await refresh(hass, entry)
    sensor = state(hass, f"{NUMBER}_heating_share")
    assert float(sensor.state) == 4.0
    assert sensor.name == "Minol Heating share of property"
    assert sensor.attributes["unit_of_measurement"] == "%"
    assert sensor.attributes["month"] == "2026-06"
    assert sensor.attributes["property"] == 120.0
    assert device_name(hass, sensor) == "Minol"

    client.consumption.return_value = [HEATING]
    await refresh(hass, entry)
    assert state(hass, f"{NUMBER}_heating_share").state == "unknown"


async def test_shares_are_collected(hass, client):
    share_id = f"minol:{NUMBER}_heating_share"

    async def collected(period="hour"):
        return [
            (dt_util.as_local(dt_util.utc_from_timestamp(row["start"])).isoformat()[:13], row["mean"])
            for row in await statistics(hass, share_id, period, {"mean"})
        ]

    async def fetch(*share):
        client.consumption.return_value = [replace(HEATING, share=PropertyShare(*share))]
        await refresh(hass, entry)
        return await collected()

    entry = await set_up(hass)
    assert await collected() == []
    assert await fetch("202606", 5.0, 120.0) == [("2026-06-01T00", 4.0)]
    # Corrected, then the next month, then a month without a value
    assert await fetch("202606", 6.0, 94.0) == [("2026-06-01T00", 6.0)]
    both = [("2026-06-01T00", 6.0), ("2026-07-01T00", 1.0)]
    assert await fetch("202607", 1.0, 99.0) == both
    assert await fetch("202608", None, 99.0) == both
    assert await collected("month") == both

    found = await get_instance(hass).async_add_executor_job(list_statistic_ids, hass, {share_id})
    assert [(s["name"], s["statistics_unit_of_measurement"]) for s in found] == [
        ("Minol Street 1 Heating share of property", "%")
    ]


async def test_report_month(hass, client):
    entry = await set_up(hass)
    assert state(hass, f"{NUMBER}_report_month").state == "2026-06"
    assert state(hass, f"{NUMBER}_report_month").entity_id == "sensor.minol_report_month"

    def water(*month):
        return replace(HOT_M3, rooms={"Kitchen": [MonthlyValue(*month)]})

    client.consumption.return_value = [HEATING, water("202607", None, "F")]
    await refresh(hass, entry)
    assert state(hass, f"{NUMBER}_report_month").state == "2026-06"
    client.consumption.return_value = [HEATING, water("202607", 1.0, None)]
    await refresh(hass, entry)
    assert state(hass, f"{NUMBER}_report_month").state == "2026-07"


async def test_last_fetch(hass, client, freezer):
    def last_fetch():
        return state(hass, f"{NUMBER}_last_fetch").state

    entry = await set_up(hass)
    first = last_fetch()
    freezer.tick(timedelta(hours=1))
    client.consumption.side_effect = MinolConnectionError("x")
    await refresh(hass, entry)
    assert state(hass, f"{NUMBER}_report_month").state == "unavailable"
    assert last_fetch() == first
    client.consumption.side_effect = None
    await refresh(hass, entry)
    assert last_fetch() > first


async def test_diagnostics_before_setup(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={**LOGIN, "user_number": NUMBER})
    entry.add_to_hass(hass)
    assert await async_get_config_entry_diagnostics(hass, entry) == {"state": "not_loaded"}


async def test_diagnostics(hass, client):
    client.consumption.return_value = [
        replace(
            heating([("202606", 4711.5, "E")], [("202606", 1.0, "F")]),
            meters=[Meter("SERIAL", "Bathroom", 8123.25, None)],
            reference={"202606": 9876.5},
            share=PropertyShare("202606", 4711.5, 6543.5),
        )
    ]
    entry = await set_up(hass)
    client.consumption.side_effect = MinolConnectionError("secret message")
    await refresh(hass, entry)
    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["state"] == "loaded"
    assert result["last_update_success"] is False
    assert result["last_error"] == ["UpdateFailed", "MinolConnectionError"]
    assert result["portal_views"] == ["100EH"]
    (item,) = result["consumption"]
    assert item["months"] == {
        "202606": {"has_value": True, "has_reference": True, "status": ["E", "F"]}
    }
    text = json.dumps(result, ensure_ascii=False)
    personal = [
        *LOGIN.values(), NUMBER, "Street 1", "Bathroom", "Kitchen", "SERIAL",
        "4711", "4712", "8123", "9876", "6543", "secret message",
    ]  # fmt: skip
    assert [value for value in personal if value in text] == []


@pytest.mark.parametrize(
    ("error", "state", "types"),
    [
        (MinolProtocolError("secret"), "setup_retry", ["UpdateFailed", "MinolProtocolError"]),
        (MinolAuthError("secret"), "setup_error", ["ConfigEntryAuthFailed", "MinolAuthError"]),
        (ValueError("secret"), "setup_retry", ["ValueError"]),
    ],
)
async def test_diagnostics_after_failed_setup(hass, client, error, state, types):
    client.consumption.side_effect = error
    entry = await set_up(hass)
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["state"] == state
    assert result["last_error"] == types
    assert result["consumption"] == []
    assert "secret" not in json.dumps(result)


async def test_brand_icon(hass):
    assert (await async_get_integration(hass, DOMAIN)).has_branding


def load(name):
    path = Path(__file__).parents[1] / "custom_components" / DOMAIN / name
    return json.loads(path.read_text(encoding="utf-8"))


def keys(data):
    return {k: keys(v) for k, v in data.items()} if isinstance(data, dict) else None


async def test_translations_and_icons_are_complete(hass, client):
    german, english = load("translations/de.json"), load("translations/en.json")
    assert keys(german) == keys(english)
    icons = load("icons.json")["entity"]["sensor"]
    assert set(icons) == set(german["entity"]["sensor"])

    share = PropertyShare("202606", 1.0, 9.0)
    cold = Consumption(Kind.COLD_WATER, "M3", HOT_M3.rooms, [], {"202606": 1.0}, share)
    with_reference = [
        replace(i, reference={"202606": 1.0}, share=share) for i in (HEATING, HOT_KWH)
    ]
    client.consumption.return_value = [*with_reference, HOT_M3, cold]
    entry = await set_up(hass)
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert len(entities) == 18
    assert {entity.translation_key for entity in entities} <= set(icons)


async def test_upgrade_moves_room_sensor_and_keeps_its_id(hass, client):
    """Until 0.2 all rooms belonged to the flat's device."""
    with patch("custom_components.minol.sensor.room_meter", return_value=None):
        client.consumption.return_value = [HEATING]
        entry = await set_up(hass)
    before = state(hass, f"{NUMBER}_heating_energy_Bathroom")
    assert before.entity_id == "sensor.minol_heating_bathroom_last_month"
    assert device_name(hass, before) == "Minol"

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    after = state(hass, f"{NUMBER}_heating_energy_Bathroom")
    assert after.entity_id == before.entity_id
    assert device_name(hass, after) == "Heat cost allocator Bathroom"


async def test_room_with_several_meters_stays_with_the_flat(hass, client):
    meters = [Meter("H1", "Bathroom", 1.0, None), Meter("H2", "Bathroom", 2.0, None)]
    client.consumption.return_value = [replace(HEATING, meters=meters)]
    await set_up(hass)
    bath = state(hass, f"{NUMBER}_heating_energy_Bathroom")
    assert device_name(hass, bath) == "Minol"
    assert bath.name == "Minol Heating Bathroom last month"


async def test_single_room_without_meter_is_not_repeated(hass, client):
    client.consumption.return_value = [replace(HOT_M3, meters=[])]
    await set_up(hass)
    assert state(hass, f"{NUMBER}_hot_water_volume") is not None
    assert state(hass, f"{NUMBER}_hot_water_volume_Kitchen") is None


async def test_factor(hass, client):
    meters = [Meter("H1", "Bathroom", 12.0, None, 2.228), Meter("H2", "Kitchen", 1.0, None)]
    water = [Meter("W1", "Kitchen", 6.2, None, 1.0)]
    client.consumption.return_value = [replace(HEATING, meters=meters), replace(HOT_M3, meters=water)]
    entry = await set_up(hass)
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("sensor", DOMAIN, f"{NUMBER}_meter_H1_factor")
    assert registry.async_get(entity_id).disabled_by is er.RegistryEntryDisabler.INTEGRATION
    registry.async_update_entity(entity_id, disabled_by=None)
    await reload(hass, entry)
    factor = state(hass, f"{NUMBER}_meter_H1_factor")
    assert factor.state == "2.228"
    assert factor.name == "Heat cost allocator Bathroom Evaluation factor"
    assert device_name(hass, factor) == "Heat cost allocator Bathroom"
    assert er.async_get(hass).async_get(factor.entity_id).entity_category == "diagnostic"
    assert state(hass, f"{NUMBER}_meter_H2_factor") is None
    assert state(hass, f"{NUMBER}_meter_W1_factor") is None


async def test_statistics_per_room(hass, client):
    entry = await set_up(hass)
    assert await rows(hass, f"{HEATING_ID}_bathroom") == [
        ("2026-04-01T00", 10.0, 10.0),
        ("2026-06-01T00", 5.0, 15.0),
    ]
    # Zero is a value, a missing month is not.
    assert await rows(hass, f"{HEATING_ID}_kitchen") == [
        ("2026-04-01T00", 1.5, 1.5),
        ("2026-06-01T00", 0.0, 1.5),
    ]

    client.consumption.return_value = [
        heating([("202604", 8.0, None), ("202606", 5.0, None)], [("202604", 1.5, None)])
    ]
    await refresh(hass, entry)
    assert await rows(hass, f"{HEATING_ID}_bathroom") == [
        ("2026-04-01T00", 8.0, 8.0),
        ("2026-06-01T00", 5.0, 13.0),
    ]


async def test_which_statistics_exist(hass, client):
    """No room statistics for a single room or for a room without any value."""
    three = heating([("202604", 1.0, None)], [("202604", 2.0, None)])
    three.rooms["Hallway"] = [MonthlyValue("202604", None, "F")]
    client.consumption.return_value = [three, HOT_M3]
    await set_up(hass)
    await async_wait_recording_done(hass)
    found = await get_instance(hass).async_add_executor_job(list_statistic_ids, hass)
    assert {s["statistic_id"]: s["name"] for s in found if s["source"] == DOMAIN} == {
        HEATING_ID: "Minol Street 1 Heating",
        f"{HEATING_ID}_bathroom": "Minol Street 1 Heating Bathroom",
        f"{HEATING_ID}_kitchen": "Minol Street 1 Heating Kitchen",
        f"minol:{NUMBER}_hot_water_volume": "Minol Street 1 Hot water",
    }


def fail_after_login(client, error):
    def consumption(user_number):
        client.password_sent = True
        raise error

    client.consumption.side_effect = consumption


async def reload(hass, entry):
    """What Home Assistant does again and again after a failed setup."""
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("error", "hours"), [(MinolProtocolError("x"), 11), (MinolConnectionError("x"), 1)]
)
async def test_failure_after_login_pauses_logins(hass, client, freezer, error, hours):
    fail_after_login(client, error)
    entry = await set_up(hass)
    freezer.tick(timedelta(hours=hours, minutes=-1))
    await reload(hass, entry)
    assert client.consumption.call_count == 1
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert "Paused until" in str(entry.runtime_data.last_exception)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"logins_paused_{LOGIN['email']}")
    assert issue.translation_placeholders["email"] == LOGIN["email"]

    client.consumption.side_effect = None
    freezer.tick(timedelta(minutes=2))
    await reload(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert not ir.async_get(hass).async_get_issue(DOMAIN, f"logins_paused_{LOGIN['email']}")


async def test_failure_before_login_does_not_pause(hass, client):
    client.consumption.side_effect = MinolProtocolError("x")
    entry = await set_up(hass)
    await reload(hass, entry)
    assert client.consumption.call_count == 2


async def test_pause_applies_to_all_flats_until_login_succeeds(hass, client):
    fail_after_login(client, MinolProtocolError("x"))
    first = await set_up(hass)
    second = MockConfigEntry(
        domain=DOMAIN,
        unique_id="000000000002",
        data={**LOGIN, "email": "ME@example.com", "user_number": "000000000002"},
    )
    second.add_to_hass(hass)
    await hass.config_entries.async_setup(second.entry_id)
    assert client.consumption.call_count == 1

    client.consumption.side_effect = None
    assert (await start(hass))["reason"] == "already_configured"
    await reload(hass, first)
    assert first.state is ConfigEntryState.LOADED


async def test_changed_time_zone_does_not_double_the_history(hass, client):
    entry = await set_up(hass)
    before = await rows(hass)
    await hass.config.async_set_time_zone("UTC")
    await refresh(hass, entry)
    await async_wait_recording_done(hass)
    await hass.config.async_set_time_zone("Europe/Berlin")  # rows() returns local time
    assert await rows(hass) == before


@pytest.mark.parametrize(
    ("bath", "kitchen", "total"),
    [
        (10.0, None, 11.5),  # kitchen missing: keep the complete sum
        (12.0, None, 12.0),  # higher even without the kitchen
        (8.0, 1.0, 9.0),  # complete, so it is a correction
    ],
)
async def test_missing_room_does_not_lower_a_complete_month(hass, client, bath, kitchen, total):
    entry = await set_up(hass)
    await rows(hass)
    client.consumption.return_value = [
        heating([("202604", bath, None)], [("202604", kitchen, None), ("202606", 0, None)])
    ]
    await refresh(hass, entry)
    assert (await rows(hass))[0] == ("2026-04-01T00", total, total)


async def test_complete_month_replaces_a_partial_one(hass, client):
    kitchen = [("202604", None, "F"), ("202606", 0, None)]
    client.consumption.return_value = [heating([("202604", 10.0, None)], kitchen)]
    entry = await set_up(hass)
    assert (await rows(hass))[0] == ("2026-04-01T00", 10.0, 10.0)
    client.consumption.return_value = [
        heating([("202604", 5.0, None)], [("202604", 1.5, None), ("202606", 0, None)])
    ]
    await refresh(hass, entry)
    assert (await rows(hass))[0] == ("2026-04-01T00", 6.5, 6.5)


async def test_no_comparison_for_a_partial_month(hass, client):
    bath = [("202605", 2.0, None), ("202606", 5.0, None)]
    kitchen = [("202605", 1.0, None), ("202606", None, "F")]
    client.consumption.return_value = [replace(heating(bath, kitchen), reference={"202606": 20.0})]
    entry = await set_up(hass)
    assert comparison(hass).state == "unknown"

    # A room that never has a value is not missing.
    kitchen = [("202605", None, "F"), ("202606", None, "F")]
    client.consumption.return_value = [replace(heating(bath, kitchen), reference={"202606": 20.0})]
    await refresh(hass, entry)
    assert float(comparison(hass).state) == -75.0


async def test_sensors_work_without_statistics(hass, client, caplog):
    with patch(
        "custom_components.minol.coordinator.async_import_statistics", side_effect=RuntimeError
    ):
        entry = await set_up(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert float(state(hass, f"{NUMBER}_heating_energy").state) == 5.0
    assert "Importing statistics failed" in caplog.text
    assert await rows(hass) == []

    await refresh(hass, entry)
    assert len(await rows(hass)) == 2


async def test_german_names(hass, client):
    hass.config.language = "de"
    bath, kitchen = HEATING.rooms.values()
    client.consumption.return_value = [replace(HEATING, rooms={"Bad": bath, "Küche": kitchen})]
    await set_up(hass)
    total = state(hass, f"{NUMBER}_heating_energy")
    assert total.name == "Minol Heizung letzter Monat"
    assert total.entity_id == "sensor.minol_heizung_letzter_monat"
    assert state(hass, f"{NUMBER}_heating_energy_Küche").name == "Minol Heizung Küche letzter Monat"
    await async_wait_recording_done(hass)
    found = await get_instance(hass).async_add_executor_job(list_statistic_ids, hass)
    assert {s["statistic_id"]: s["name"] for s in found if s["source"] == DOMAIN} == {
        HEATING_ID: "Minol Street 1 Heizung",
        f"{HEATING_ID}_bad": "Minol Street 1 Heizung Bad",
        f"{HEATING_ID}_kuche": "Minol Street 1 Heizung Küche",
    }


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (MinolConnectionError("HTTP 503"), "Minol cannot be reached: HTTP 503"),
        (MinolProtocolError("odd"), "Minol answered unexpectedly: odd"),
    ],
)
async def test_errors_are_translated(hass, client, error, message):
    client.consumption.side_effect = error
    entry = await set_up(hass)
    assert str(entry.runtime_data.last_exception) == message


async def reconfigure(hass, entry, login):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
    )
    assert result["step_id"] == "reconfigure"
    return await hass.config_entries.flow.async_configure(result["flow_id"], login)


async def test_reconfigure(hass, client):
    entry = await set_up(hass)
    client.tenants.side_effect = MinolAuthError("x")
    new = {"email": "new@example.com", "password": "new"}
    result = await reconfigure(hass, entry, new)
    assert result["errors"] == {"base": "invalid_auth"}

    client.tenants.side_effect = None
    result = await hass.config_entries.flow.async_configure(result["flow_id"], new)
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert entry.data == {**new, "user_number": NUMBER}
    assert entry.state is ConfigEntryState.LOADED


async def test_reconfigure_with_other_account(hass, client):
    entry = await set_up(hass)
    client.tenants.return_value = [Tenant("000000000002", "Street 2")]
    result = await reconfigure(hass, entry, {"email": "other@example.com", "password": "x"})
    assert result["reason"] == "other_account"
    assert entry.data["email"] == LOGIN["email"]


async def test_only_devices_of_removed_meters_can_be_deleted(hass, client):
    entry = await set_up(hass)
    devices = dr.async_get(hass)
    client.consumption.return_value = [replace(HEATING, meters=[Meter("H2", "Bathroom", 1.0, None)])]
    await refresh(hass, entry)

    def device(identifier):
        return devices.async_get_device_by_identifier((DOMAIN, identifier), entry.entry_id)

    assert await async_remove_config_entry_device(hass, entry, device(f"{NUMBER}_H1"))
    assert not await async_remove_config_entry_device(hass, entry, device(f"{NUMBER}_H2"))
    assert not await async_remove_config_entry_device(hass, entry, device(NUMBER))
