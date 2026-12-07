"""Integration inside a real Home Assistant, with a fake client. All data is made up."""

from dataclasses import replace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER, ConfigEntryState
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.minol.const import DOMAIN
from custom_components.minol.errors import (
    MinolAuthError,
    MinolConnectionError,
    MinolProtocolError,
)
from custom_components.minol.models import Consumption, Kind, Meter, MonthlyValue, Tenant

NUMBER = "000000000001"
LOGIN = {"email": "me@example.com", "password": "old"}
HEATING_ID = f"minol:{NUMBER}_heating_energy"


def heating(bath, kitchen):
    """Months given as (month, value, status)."""
    return Consumption(
        Kind.HEATING,
        "KWH",
        {"Bad": [MonthlyValue(*m) for m in bath], "Küche": [MonthlyValue(*m) for m in kitchen]},
        [Meter("H1", "Bad", 12.0, None)],
    )


HEATING = heating(
    [("202604", 10.0, None), ("202605", None, "F"), ("202606", 5.0, "E")],
    [("202604", 1.5, None), ("202605", None, "F"), ("202606", 0, None)],
)
WATER_METERS = [Meter("W0", "Küche", None, "F"), Meter("W1", "Küche", 6.2, None)]
HOT_KWH = Consumption(
    Kind.HOT_WATER, "KWH", {"Küche": [MonthlyValue("202606", 50.0, None)]}, WATER_METERS
)
HOT_M3 = replace(HOT_KWH, unit="M3", rooms={"Küche": [MonthlyValue("202606", 0.8, None)]})


@pytest.fixture(autouse=True)
async def prepare(recorder_mock, enable_custom_integrations, hass):
    hass.config.language = "de"
    await hass.config.async_set_time_zone("Europe/Berlin")


@pytest.fixture
def client():
    with patch("custom_components.minol.coordinator.PortalClient") as cls:
        mock = cls.return_value
        mock.tenants = AsyncMock(return_value=[Tenant(NUMBER, "Weg 1")])
        mock.consumption = AsyncMock(return_value=[HEATING, HOT_KWH, HOT_M3])
        yield mock


async def set_up(hass):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Minol Weg 1",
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


async def test_sensors(hass, client, caplog):
    entry = await set_up(hass)
    assert entry.state is ConfigEntryState.LOADED

    total = state(hass, f"{NUMBER}_heating_energy")
    assert float(total.state) == 5.0
    assert total.name == "Minol Heizung letzter Monat"
    assert total.attributes["month"] == "2026-06"
    assert total.attributes["provisional"] is True
    assert "state_class" not in total.attributes

    kitchen = state(hass, f"{NUMBER}_heating_energy_Küche")
    assert float(kitchen.state) == 0
    assert kitchen.name == "Minol Heizung Küche letzter Monat"
    assert kitchen.attributes["provisional"] is False

    reading = state(hass, f"{NUMBER}_meter_W1")
    assert reading.state == "6.2"
    assert reading.name == "Warmwasserzähler Küche Zählerstand"
    assert reading.attributes["unit_of_measurement"] == "m³"
    assert "unit_of_measurement" not in state(hass, f"{NUMBER}_meter_H1").attributes

    # Hot water is delivered twice but has one working meter; W0 has no reading.
    assert state(hass, f"{NUMBER}_meter_W0") is None
    assert len(dr.async_get(hass).devices) == 3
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
    assert state(hass, f"{NUMBER}_heating_energy_Bad").state == "unknown"


async def test_replaced_meter_is_added_later(hass, client):
    entry = await set_up(hass)
    client.consumption.return_value = [replace(HEATING, meters=[Meter("H2", "Bad", 1.0, None)])]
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


async def start(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    return await hass.config_entries.flow.async_configure(result["flow_id"], LOGIN)


async def test_flow_one_flat(hass, client):
    result = await start(hass)
    assert result["type"] == "create_entry"
    assert result["title"] == "Minol Weg 1"
    assert result["data"] == {**LOGIN, "user_number": NUMBER}
    await hass.async_block_till_done()
    assert (await start(hass))["reason"] == "already_configured"


async def test_flow_several_flats(hass, client):
    client.tenants.return_value = [Tenant(NUMBER, "Weg 1"), Tenant("000000000002", "Weg 2")]
    result = await start(hass)
    assert result["step_id"] == "flat"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"user_number": "000000000002"}
    )
    assert result["title"] == "Minol Weg 2"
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
    assert (await start(hass))["errors"] == {"base": "no_flat"}
