"""Shared fixtures: real Home Assistant, a fictional API, fixed time."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

# The test plugin ships its own empty custom_components package. Import ours first so
# Home Assistant finds this integration rather than an empty namespace.
import custom_components.qld_servo_price  # noqa: F401

from .payload import HOME, PERSON, PRICES, PRICES_URL, SITES, SITES_URL, WORK


@pytest.fixture(autouse=True)
def _auto(
    recorder_mock: Any, enable_custom_integrations: None, _enable_all_entities: None
) -> Generator[None]:
    """Recorder must start before hass is built; custom integrations on; every entity
    enabled so the goldens pin the disabled-by-default ones too (their registry flag is
    still recorded)."""
    yield


@pytest.fixture
def _enable_all_entities() -> Generator[None]:
    """Create every entity enabled, including disabled-by-default ones."""
    from unittest.mock import PropertyMock, patch

    from homeassistant.helpers.entity import Entity

    with patch.object(
        Entity, "entity_registry_enabled_default", new_callable=PropertyMock, return_value=True
    ):
        yield


@pytest.fixture
def api(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """Serve the fictional payload on both API endpoints."""
    aioclient_mock.get(SITES_URL, json=SITES)
    aioclient_mock.get(PRICES_URL, json=PRICES)
    return aioclient_mock


async def setup_world(hass: HomeAssistant) -> None:
    """Zones and trackers the scenarios point at."""
    assert await async_setup_component(hass, "zone", {})
    await hass.async_block_till_done()
    hass.states.async_set(
        "zone.home", "0", {"latitude": HOME[0], "longitude": HOME[1], "friendly_name": "Home"}
    )
    hass.states.async_set(
        "zone.work", "0", {"latitude": WORK[0], "longitude": WORK[1], "friendly_name": "Work"}
    )
    hass.states.async_set(
        "person.alex",
        "home",
        {"latitude": PERSON[0], "longitude": PERSON[1], "friendly_name": "Alex"},
    )
    hass.states.async_set("device_tracker.no_gps", "home", {"friendly_name": "No GPS"})
