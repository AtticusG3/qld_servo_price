"""Config flow, location subentries, reauth and removal on real Home Assistant."""

from __future__ import annotations

from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState, ConfigSubentryData
from homeassistant.const import CONF_LATITUDE, CONF_LONGITUDE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from .conftest import setup_world
from .payload import PRICES, PRICES_URL, SITES, SITES_URL, TOKEN

DOMAIN = "qld_servo_price"


def _location(
    zone: str, *, fuels: list[str], tracker: str | None = None, radius: int = 5
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "zone": zone,
        "radius": radius,
        "fuel_types": fuels,
        "enable_geo_entities": False,
    }
    if tracker:
        data["location_entity"] = tracker
    return data


async def _loaded_entry(
    hass: HomeAssistant, *locations: tuple[str, str, dict[str, Any]]
) -> MockConfigEntry:
    await setup_world(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="QLD Service Station Prices",
        data={"subscriber_token": TOKEN},
        version=2,
        minor_version=1,
        subentries_data=[
            ConfigSubentryData(data=data, subentry_type="location", title=title, unique_id=uid)
            for title, uid, data in locations
        ],
    )
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


@pytest.fixture(autouse=True)
def _time(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-12-01T00:00:00+00:00")


# --- the token entry ---------------------------------------------------------------


async def test_setup_with_a_good_token(hass: HomeAssistant, api: AiohttpClientMocker) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"subscriber_token": "new-token"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"subscriber_token": "new-token"}
    assert api.mock_calls[-1][3]["Authorization"] == "FPDAPI SubscriberToken=new-token"


@pytest.mark.parametrize(
    ("status", "exc", "error"),
    [
        (401, None, "invalid_auth"),
        (403, None, "invalid_auth"),
        (500, None, "cannot_connect"),
        (None, TimeoutError, "cannot_connect"),
    ],
)
async def test_setup_with_a_bad_token(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    status: int | None,
    exc: type[Exception] | None,
    error: str,
) -> None:
    if exc:
        aioclient_mock.get(SITES_URL, exc=exc)
    else:
        aioclient_mock.get(SITES_URL, status=status)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"subscriber_token": "bad"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}


async def test_only_one_entry(hass: HomeAssistant, api: AiohttpClientMocker) -> None:
    await _loaded_entry(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_reauth_updates_the_token_for_every_location(
    hass: HomeAssistant, api: AiohttpClientMocker
) -> None:
    """Version 1 bug: reauth fixed only the entry it ran on; the rest kept the old token."""
    entry = await _loaded_entry(
        hass,
        ("Fuel near Home", "zone:zone.home", _location("zone.home", fuels=["12"])),
        ("Fuel near Work", "zone:zone.work", _location("zone.work", fuels=["12"])),
    )
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"subscriber_token": "fresh"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    await hass.async_block_till_done()
    assert entry.data == {"subscriber_token": "fresh"}
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.api._token == "fresh"  # one client, used by every location


async def test_reauth_rejects_a_bad_token(hass: HomeAssistant, api: AiohttpClientMocker) -> None:
    entry = await _loaded_entry(hass)
    api.clear_requests()
    api.get(SITES_URL, status=401)
    result = await entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"subscriber_token": "still-bad"}
    )
    assert result["errors"] == {"base": "invalid_auth"}
    assert entry.data == {"subscriber_token": TOKEN}


async def test_reconfigure_changes_the_token(hass: HomeAssistant, api: AiohttpClientMocker) -> None:
    entry = await _loaded_entry(hass)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"subscriber_token": "rotated"}
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data == {"subscriber_token": "rotated"}


async def test_rejected_token_starts_reauth(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(SITES_URL, status=401)
    aioclient_mock.get(PRICES_URL, status=401)
    await setup_world(hass)
    entry = MockConfigEntry(domain=DOMAIN, data={"subscriber_token": "revoked"}, version=2)
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [f["context"]["source"] for f in flows] == ["reauth"]


async def test_api_down_retries_setup(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(SITES_URL, exc=TimeoutError)
    aioclient_mock.get(PRICES_URL, exc=TimeoutError)
    await setup_world(hass)
    entry = MockConfigEntry(domain=DOMAIN, data={"subscriber_token": TOKEN}, version=2)
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


# --- locations ---------------------------------------------------------------------


async def test_add_a_zone_location(hass: HomeAssistant, api: AiohttpClientMocker) -> None:
    entry = await _loaded_entry(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "location"), context={"source": "user"}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _location("zone.work", fuels=["12", "5"], radius=3)
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    (location,) = entry.subentries.values()
    assert location.title == "Fuel near Work"
    assert location.unique_id == "zone:zone.work"
    assert (location.data[CONF_LATITUDE], location.data[CONF_LONGITUDE]) == (-27.60, 153.12)
    state = hass.states.get("sensor.fuel_near_work_best_e10_nearby")
    assert state is not None and state.state == "180.9"


async def test_add_a_tracked_person(hass: HomeAssistant, api: AiohttpClientMocker) -> None:
    entry = await _loaded_entry(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "location"), context={"source": "user"}
    )
    schema_keys = {str(k) for k in result["data_schema"].schema}
    assert "location_entity" in schema_keys
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _location("zone.home", fuels=["12"], tracker="person.alex")
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    (location,) = entry.subentries.values()
    assert (location.title, location.unique_id) == ("Fuel near Alex", "location:person.alex")


async def test_unknown_zone(hass: HomeAssistant, api: AiohttpClientMocker) -> None:
    entry = await _loaded_entry(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "location"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _location("zone.nowhere", fuels=["12"])
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"zone": "zone_not_found"}


async def test_tracker_dropdown_offers_only_entities_with_a_position(
    hass: HomeAssistant, api: AiohttpClientMocker
) -> None:
    entry = await _loaded_entry(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "location"), context={"source": "user"}
    )
    field = next(k for k in result["data_schema"].schema if str(k) == "location_entity")
    options = result["data_schema"].schema[field].config["options"]
    assert [o["value"] for o in options] == ["person.alex"]  # not device_tracker.no_gps


@pytest.mark.parametrize(
    ("change", "error"),
    [("remove", "location_entity_not_found"), ("lose_gps", "location_entity_missing_coordinates")],
)
async def test_tracker_changes_while_the_form_is_open(
    hass: HomeAssistant, api: AiohttpClientMocker, change: str, error: str
) -> None:
    entry = await _loaded_entry(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "location"), context={"source": "user"}
    )
    if change == "remove":
        hass.states.async_remove("person.alex")
    else:
        hass.states.async_set("person.alex", "unknown", {"friendly_name": "Alex"})
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _location("zone.home", fuels=["12"], tracker="person.alex")
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"location_entity": error}


async def test_same_zone_twice_is_refused(hass: HomeAssistant, api: AiohttpClientMocker) -> None:
    entry = await _loaded_entry(
        hass, ("Fuel near Home", "zone:zone.home", _location("zone.home", fuels=["12"]))
    )
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "location"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _location("zone.home", fuels=["3"])
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_a_location_takes_effect(
    hass: HomeAssistant, api: AiohttpClientMocker
) -> None:
    """Version 1 bug: once options were saved, a reconfigure was silently ignored."""
    entry = await _loaded_entry(
        hass, ("Fuel near Home", "zone:zone.home", _location("zone.home", fuels=["12"]))
    )
    (location,) = entry.subentries.values()
    result = await entry.start_subentry_reconfigure_flow(hass, location.subentry_id)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _location("zone.work", fuels=["12"], radius=3)
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    location = entry.subentries[location.subentry_id]
    assert location.title == "Fuel near Work"
    assert location.data["zone"] == "zone.work"
    sites = entry.runtime_data.data.locations[location.subentry_id]["sites"]
    assert {s["name"] for s in sites.values()} == {"Work Fuel"}


async def test_location_flows_wait_for_a_working_entry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(SITES_URL, exc=TimeoutError)
    aioclient_mock.get(PRICES_URL, exc=TimeoutError)
    await setup_world(hass)
    entry = MockConfigEntry(domain=DOMAIN, data={"subscriber_token": TOKEN}, version=2)
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "location"), context={"source": "user"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "entry_not_loaded"


async def test_removing_a_location_removes_its_entities(
    hass: HomeAssistant, api: AiohttpClientMocker
) -> None:
    entry = await _loaded_entry(
        hass,
        ("Fuel near Home", "zone:zone.home", _location("zone.home", fuels=["12"])),
        ("Fuel near Work", "zone:zone.work", _location("zone.work", fuels=["12"])),
    )
    work = next(s for s in entry.subentries.values() if s.title == "Fuel near Work")
    ent_reg = er.async_get(hass)
    assert ent_reg.async_get("sensor.fuel_near_work_best_e10_nearby") is not None
    hass.config_entries.async_remove_subentry(entry, work.subentry_id)
    await hass.async_block_till_done()
    assert ent_reg.async_get("sensor.fuel_near_work_best_e10_nearby") is None
    assert hass.states.get("sensor.fuel_near_home_best_e10_nearby").state == "179.9"
    assert entry.state is ConfigEntryState.LOADED


async def test_unload_and_reload(hass: HomeAssistant, api: AiohttpClientMocker) -> None:
    entry = await _loaded_entry(
        hass,
        (
            "Fuel near Alex",
            "location:person.alex",
            _location("zone.home", fuels=["12"], tracker="person.alex"),
        ),
    )
    coordinator = entry.runtime_data
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    # The tracker listener went with the entry: a move does nothing now.
    hass.states.async_set("person.alex", "away", {"latitude": -27.56, "longitude": 153.10})
    await hass.async_block_till_done()
    assert coordinator._listeners == {}
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.fuel_near_alex_best_e10_nearby").state == "177.9"


async def test_refresh_service_reports_a_failure(
    hass: HomeAssistant, api: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    from homeassistant.exceptions import HomeAssistantError

    await _loaded_entry(hass)
    api.clear_requests()
    api.get(SITES_URL, exc=TimeoutError)
    api.get(PRICES_URL, json=PRICES)
    freezer.tick(600)  # past the cache
    with pytest.raises(HomeAssistantError, match="Refresh failed"):
        await hass.services.async_call(DOMAIN, "refresh_prices", {}, blocking=True)
    _ = SITES


async def test_changing_a_location_removes_entities_it_no_longer_has(
    hass: HomeAssistant, api: AiohttpClientMocker
) -> None:
    """Dropping a fuel, shrinking the radius or turning off map pins must not leave
    unavailable entities behind (2.1.1 cleaned these up; keep doing so)."""
    data = _location("zone.home", fuels=["12", "3"])
    data["enable_geo_entities"] = True
    entry = await _loaded_entry(hass, ("Fuel near Home", "zone:zone.home", data))
    ent_reg = er.async_get(hass)
    gone = [
        "sensor.fuel_near_home_alpha_fuel_diesel",  # fuel dropped
        "sensor.fuel_near_home_best_diesel_nearby",  # fuel dropped
        "sensor.fuel_near_home_charlie_gas_e10",  # out of the smaller radius
    ]
    kept = ["sensor.fuel_near_home_alpha_fuel_e10", "sensor.fuel_near_home_best_e10_nearby"]
    for entity_id in gone + kept:
        assert ent_reg.async_get(entity_id) is not None, entity_id
    pins = [e.entity_id for e in ent_reg.entities.values() if e.domain == "geo_location"]
    assert pins

    (location,) = entry.subentries.values()
    result = await entry.start_subentry_reconfigure_flow(hass, location.subentry_id)
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _location("zone.home", fuels=["12"], radius=1)
    )
    assert result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()

    for entity_id in gone + pins:
        assert ent_reg.async_get(entity_id) is None, entity_id
    for entity_id in kept:
        assert ent_reg.async_get(entity_id) is not None, entity_id
        assert hass.states.get(entity_id).state != "unavailable", entity_id
    # Statewide sensors follow the fuels too.
    assert ent_reg.async_get("sensor.qld_statewide_prices_best_diesel_in_qld") is None
    assert ent_reg.async_get("sensor.qld_statewide_prices_best_e10_in_qld") is not None


@pytest.mark.parametrize("bad", ["", "not a number", "nan-ish", [1, 2]])
async def test_malformed_tracker_coordinates_are_a_form_error(
    hass: HomeAssistant, api: AiohttpClientMocker, bad: Any
) -> None:
    """A tracker with non-numeric coordinates is not offered, and picking it anyway
    gives a form error instead of crashing the flow."""
    entry = await _loaded_entry(hass)
    hass.states.async_set("device_tracker.bad_gps", "home", {"latitude": bad, "longitude": 153.0})
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "location"), context={"source": "user"}
    )
    field = next(k for k in result["data_schema"].schema if str(k) == "location_entity")
    options = result["data_schema"].schema[field].config["options"]
    assert "device_tracker.bad_gps" not in [o["value"] for o in options]

    # Coordinates go bad while the form is open (the dropdown was built earlier).
    hass.states.async_set("person.alex", "home", {"latitude": bad, "longitude": 153.0})
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _location("zone.home", fuels=["12"], tracker="person.alex")
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"location_entity": "location_entity_missing_coordinates"}


async def test_zone_with_malformed_coordinates_is_a_form_error(
    hass: HomeAssistant, api: AiohttpClientMocker
) -> None:
    entry = await _loaded_entry(hass)
    hass.states.async_set("zone.broken", "0", {"latitude": "x", "longitude": 153.0})
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "location"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], _location("zone.broken", fuels=["12"])
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"zone": "zone_not_found"}
