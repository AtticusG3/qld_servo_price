"""Golden characterisation: what each scenario shows a user, end to end on real HA.

Written against the version 1 code (one config entry per location) before the move to
subentries. The entries are created as version 1, so after the change these same tests
also prove the migration keeps every entity ID, name, state and attribute.
"""

from __future__ import annotations

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from .conftest import setup_world
from .golden_util import check, snapshot
from .payload import SCENARIOS

DOMAIN = "qld_servo_price"


async def _unload_all(hass: HomeAssistant) -> None:
    """Unload in reverse order. Version 1 hands the master role to the next entry on
    unload and reloads it, so unloading the master first leaves a reload in flight."""
    for entry in reversed(hass.config_entries.async_entries(DOMAIN)):
        if entry.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


@pytest.fixture(autouse=True)
async def _clean(hass: HomeAssistant):
    yield
    await _unload_all(hass)


async def _load(hass: HomeAssistant, scenario: str) -> list[MockConfigEntry]:
    await setup_world(hass)
    entries = []
    for entry_id, unique_id, title, data in SCENARIOS[scenario]:
        entry = MockConfigEntry(
            domain=DOMAIN,
            entry_id=entry_id,
            unique_id=unique_id,
            title=title,
            data=data,
            version=1,
            minor_version=1,
        )
        entry.add_to_hass(hass)
        entries.append(entry)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    return entries


@pytest.mark.parametrize("scenario", sorted(SCENARIOS))
async def test_scenario(
    hass: HomeAssistant, api: AiohttpClientMocker, freezer: FrozenDateTimeFactory, scenario: str
) -> None:
    freezer.move_to("2026-12-01T00:00:00+00:00")
    await _load(hass, scenario)
    check(f"scenario_{scenario}", {"api_calls": api.call_count, "entities": snapshot(hass)})


async def test_tracked_person_moves(
    hass: HomeAssistant, api: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """A tracked person moving recomputes from the cache, with no extra API calls."""
    freezer.move_to("2026-12-01T00:00:00+00:00")
    await _load(hass, "three_locations_with_map")
    calls = api.call_count
    hass.states.async_set(
        "person.alex", "away", {"latitude": -27.56, "longitude": 153.10, "friendly_name": "Alex"}
    )
    await hass.async_block_till_done()
    check(
        "person_moves",
        {"extra_api_calls": api.call_count - calls, "entities": snapshot(hass, history=False)},
    )


async def test_refresh_service_and_cache(
    hass: HomeAssistant, api: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """Manual refresh inside the 5-minute cache window reuses it; after it, one fetch."""
    freezer.move_to("2026-12-01T00:00:00+00:00")
    await _load(hass, "three_locations_with_map")
    first = api.call_count
    await hass.services.async_call(DOMAIN, "refresh_prices", {}, blocking=True)
    freezer.tick(15)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    inside = api.call_count - first
    freezer.tick(360)
    await hass.services.async_call(DOMAIN, "refresh_prices", {}, blocking=True)
    freezer.tick(15)  # past the request_refresh debouncer
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    after = api.call_count - first - inside
    check(
        "refresh_cache",
        {"first_load_calls": first, "refresh_inside_window": inside, "refresh_after_window": after},
    )


async def test_unload_everything(
    hass: HomeAssistant, api: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-01T00:00:00+00:00")
    entries = await _load(hass, "three_locations_with_map")
    await _unload_all(hass)
    left = sorted(
        s.entity_id
        for s in hass.states.async_all()
        if s.state != "unavailable" and s.entity_id.split(".")[0] in ("sensor", "geo_location")
    )
    check(
        "unload",
        {
            "service_left": hass.services.has_service(DOMAIN, "refresh_prices"),
            "domain_data_left": DOMAIN in hass.data,
            "live_entities_left": left,
            "entries": len(entries) > 0,
        },
    )
