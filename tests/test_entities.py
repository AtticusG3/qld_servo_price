"""Entity behaviour that the goldens do not reach: history, devices, diagnostics."""

from __future__ import annotations

from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from .conftest import setup_world
from .payload import PRICES, PRICES_URL, SITES, SITES_URL, TOKEN

DOMAIN = "qld_servo_price"


def _location(zone: str, fuels: list[str], **extra: Any) -> dict[str, Any]:
    return {"zone": zone, "radius": 5, "fuel_types": fuels, "enable_geo_entities": False, **extra}


async def _entry(
    hass: HomeAssistant, *locations: tuple[str, str, dict[str, Any]]
) -> MockConfigEntry:
    await setup_world(hass)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="QLD Service Station Prices",
        data={"subscriber_token": TOKEN},
        version=2,
        subentries_data=[
            ConfigSubentryData(data=d, subentry_type="location", title=t, unique_id=u)
            for t, u, d in locations
        ],
    )
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    return entry


@pytest.fixture(autouse=True)
def _time(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-12-01T00:00:00+00:00")


async def test_history_lows_and_averages(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """Three days of prices give the 7- and 14-day low, average and age of the low."""

    def serve(price: int) -> None:
        aioclient_mock.clear_requests()
        aioclient_mock.get(SITES_URL, json=SITES)
        aioclient_mock.get(
            PRICES_URL,
            json={"SitePrices": [{"SiteId": 1, "FuelId": 12, "Price": price}]},
        )

    serve(1900)
    entry = await _entry(hass, ("Fuel near Home", "zone:zone.home", _location("zone.home", ["12"])))
    sensor = "sensor.fuel_near_home_alpha_fuel_e10"
    for price in (1800, 1850):
        await async_wait_recording_done(hass)
        freezer.tick(86400)
        serve(price)
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    # History is read when the location's prices change, before HA records the new
    # state; a tracker move (same prices, new view) makes it read again.
    hass.states.async_set("zone.home", "0", {"latitude": -27.4701, "longitude": 153.02})
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    attrs = hass.states.get(sensor).attributes
    assert hass.states.get(sensor).state == "185.0"
    assert attrs["7_day_low"] == "180.0 ¢/L"
    assert attrs["14_day_low"] == "180.0 ¢/L"
    assert attrs["days_since_7_day_low"] == "1 days"
    # The average is over recorded state rows, so how many rows exist when it is read
    # depends on recorder timing; it must sit between the low and the high.
    average = float(attrs["14_day_average"].split()[0])
    assert 180.0 < average < 190.0


async def test_another_locations_tracker_does_not_touch_this_one(
    hass: HomeAssistant, api: AiohttpClientMocker
) -> None:
    entry = await _entry(
        hass,
        ("Fuel near Home", "zone:zone.home", _location("zone.home", ["12"])),
        (
            "Fuel near Alex",
            "location:person.alex",
            _location("zone.home", ["12"], location_entity="person.alex"),
        ),
    )
    home = "sensor.fuel_near_home_best_e10_nearby"
    before = hass.states.get(home).last_reported
    hass.states.async_set("person.alex", "away", {"latitude": -27.56, "longitude": 153.10})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.fuel_near_alex_best_e10_nearby").state == "177.9"
    assert hass.states.get(home).last_reported == before
    # Same position again: nothing to recompute.
    hass.states.async_set("person.alex", "away", {"latitude": -27.56, "longitude": 153.10, "x": 1})
    await hass.async_block_till_done()
    assert entry.runtime_data.last_update_success


async def test_tracker_without_position_falls_back_to_the_zone(
    hass: HomeAssistant, api: AiohttpClientMocker
) -> None:
    await _entry(
        hass,
        (
            "Fuel near Alex",
            "location:person.alex",
            _location("zone.work", ["12"], location_entity="person.alex", radius=3),
        ),
    )
    hass.states.async_set("person.alex", "unknown", {"friendly_name": "Alex"})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.fuel_near_alex_best_e10_nearby").state == "180.9"  # Work Fuel


async def test_station_leaving_range_goes_unknown(
    hass: HomeAssistant, api: AiohttpClientMocker
) -> None:
    await _entry(
        hass,
        (
            "Fuel near Alex",
            "location:person.alex",
            _location(
                "zone.home",
                ["12"],
                location_entity="person.alex",
                radius=1,
                enable_geo_entities=True,
            ),
        ),
    )
    pin = "geo_location.fuel_near_alex_e10_179_9_bravo_servo"
    assert hass.states.get(pin) is not None
    # Out at sea: no station within 1 km.
    hass.states.async_set("person.alex", "away", {"latitude": -27.0, "longitude": 154.5})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.fuel_near_alex_bravo_servo_e10").state == "unknown"
    assert hass.states.get("sensor.fuel_near_alex_best_e10_nearby").state == "unknown"
    assert hass.states.get(pin).attributes.get("latitude") is None


async def test_poll_runs_on_schedule(
    hass: HomeAssistant, api: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    await _entry(hass, ("Fuel near Home", "zone:zone.home", _location("zone.home", ["12"])))
    calls = api.call_count
    freezer.tick(6 * 3600 + 1)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert api.call_count - calls == 2


async def test_devices_cannot_be_deleted_while_in_use(
    hass: HomeAssistant, api: AiohttpClientMocker, hass_ws_client: Any
) -> None:
    from custom_components.qld_servo_price import async_remove_config_entry_device

    entry = await _entry(hass, ("Fuel near Home", "zone:zone.home", _location("zone.home", ["12"])))
    dev_reg = dr.async_get(hass)
    (location,) = entry.subentries.values()
    in_use = dev_reg.async_get_device_by_identifier(
        (DOMAIN, f"zone_{location.subentry_id}"), entry.entry_id
    )
    statewide = dev_reg.async_get_device_by_identifier(
        (DOMAIN, "qld_statewide_global"), entry.entry_id
    )
    assert in_use is not None and statewide is not None
    assert not await async_remove_config_entry_device(hass, entry, in_use)
    assert not await async_remove_config_entry_device(hass, entry, statewide)
    stale = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, "zone_gone")}
    )
    assert await async_remove_config_entry_device(hass, entry, stale)


async def test_diagnostics_redact_the_token(
    hass: HomeAssistant, api: AiohttpClientMocker, hass_client: ClientSessionGenerator
) -> None:
    entry = await _entry(hass, ("Fuel near Home", "zone:zone.home", _location("zone.home", ["12"])))
    diag = await get_diagnostics_for_config_entry(hass, hass_client, entry)
    assert TOKEN not in str(diag)
    assert diag["entry"]["data"] == {"subscriber_token": "**REDACTED**"}
    assert diag["download"]["sites"] == len(SITES["S"])
    assert diag["download"]["prices"] == len(PRICES["SitePrices"])
    (summary,) = diag["locations"].values()
    # Alpha, Bravo, Charlie within 5 km of home (the no-coordinate site is skipped).
    assert summary == {"sites_in_range": 3, "cheapest_fuel_ids": ["12", "3", "4", "5"]}
