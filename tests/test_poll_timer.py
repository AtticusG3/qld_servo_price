"""A tracked person moving must not postpone the scheduled price poll."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from .conftest import setup_world
from .payload import SCENARIOS

DOMAIN = "qld_servo_price"


async def test_moving_tracker_does_not_postpone_the_poll(
    hass: HomeAssistant, api: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-01T00:00:00+00:00")
    await setup_world(hass)
    entry_id, unique_id, title, data = SCENARIOS["three_locations_with_map"][
        2
    ]  # tracks person.alex
    entry = MockConfigEntry(
        domain=DOMAIN,
        entry_id=entry_id,
        unique_id=unique_id,
        title=title,
        data={**data, "is_master": True},
        version=1,
        minor_version=1,
    )
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    first = api.call_count

    # Alex moves a little every 30 minutes for 7 hours; the poll is every 6 hours.
    for step in range(14):
        freezer.tick(timedelta(minutes=30))
        lat = -27.48 + 0.001 * (step + 1)
        hass.states.async_set("person.alex", "away", {"latitude": lat, "longitude": 153.03})
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

    assert api.call_count - first == 2, "one scheduled poll (2 API calls) within 7 hours"
    if entry.state is ConfigEntryState.LOADED:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
