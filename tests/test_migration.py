"""Version 1 (one entry per location) to version 2 (one entry, location subentries)."""

from __future__ import annotations

import json
from pathlib import Path

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from .conftest import setup_world
from .payload import SCENARIOS, TOKEN

DOMAIN = "qld_servo_price"
FIXTURE = json.loads(
    (Path(__file__).parent / "fixtures" / "v1_registry_three_locations.json").read_text()
)


def _add_v1_entries(
    hass: HomeAssistant, disabled: frozenset[str] = frozenset()
) -> dict[str, MockConfigEntry]:
    entries = {}
    for entry_id, unique_id, title, data in SCENARIOS["three_locations_with_map"]:
        entry = MockConfigEntry(
            domain=DOMAIN,
            entry_id=entry_id,
            unique_id=unique_id,
            title=title,
            data=data,
            version=1,
            minor_version=1,
            disabled_by=ConfigEntryDisabler.USER if entry_id in disabled else None,
        )
        entry.add_to_hass(hass)
        entries[entry_id] = entry
    return entries


def _rebuild_v1_registry(hass: HomeAssistant) -> None:
    """The registry 2.1.1 left behind, from the captured fixture."""
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    devices: dict[tuple[str, str], str] = {}
    for device in FIXTURE["devices"]:
        identifiers = {tuple(i) for i in device["identifiers"]}
        created = dev_reg.async_get_or_create(
            config_entry_id=device["config_entry_id"],
            identifiers=identifiers,
            name=device["name"],
            model=device["model"],
            manufacturer=device["manufacturer"],
            entry_type=dr.DeviceEntryType.SERVICE,
        )
        for identifier in identifiers:
            devices[identifier] = created.id
    for entity in FIXTURE["entities"]:
        domain, object_id = entity["entity_id"].split(".", 1)
        device_id = (
            devices[tuple(entity["device_identifiers"][0])]
            if entity["device_identifiers"]
            else None
        )
        ent_reg.async_get_or_create(
            domain,
            DOMAIN,
            entity["unique_id"],
            suggested_object_id=object_id,
            config_entry=hass.config_entries.async_get_entry(entity["config_entry_id"]),
            device_id=device_id,
            has_entity_name=entity["has_entity_name"],
            original_name=entity["original_name"],
        )


async def _start(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()


async def test_migration_keeps_every_entity_id(
    hass: HomeAssistant, api: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-01T00:00:00+00:00")
    await setup_world(hass)
    _add_v1_entries(hass)
    _rebuild_v1_registry(hass)
    ir.async_create_issue(
        hass,
        DOMAIN,
        "entry_work_auth",
        is_fixable=True,
        severity=ir.IssueSeverity.ERROR,
        translation_key="auth_update_failed",
    )
    await _start(hass)

    entries = hass.config_entries.async_entries(DOMAIN)
    assert len(entries) == 1
    entry = entries[0]
    assert entry.entry_id == "entry_home"  # the old master is kept
    assert (entry.version, entry.minor_version) == (2, 1)
    assert dict(entry.data) == {"subscriber_token": TOKEN}
    assert entry.state is ConfigEntryState.LOADED
    assert {s.subentry_id: (s.title, s.unique_id) for s in entry.subentries.values()} == {
        "entry_home": ("Fuel near Home", "zone:zone.home"),
        "entry_work": ("Fuel near Work", "zone:zone.work"),
        "entry_alex": ("Fuel near Alex", "location:person.alex"),
    }
    assert "is_master" not in entry.subentries["entry_home"].data
    assert "subscriber_token" not in entry.subentries["entry_work"].data

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    for old in FIXTURE["entities"]:
        domain = old["entity_id"].split(".")[0]
        entity_id = ent_reg.async_get_entity_id(domain, DOMAIN, old["unique_id"])
        assert entity_id == old["entity_id"], old["unique_id"]
        moved = ent_reg.async_get(entity_id)
        assert moved is not None
        assert moved.config_entry_id == "entry_home"
        statewide = old["unique_id"].startswith(
            ("qld_servo_price_global_", "qld_servo_price_tracked_")
        )
        assert moved.config_subentry_id == (None if statewide else old["config_entry_id"])
    for old in FIXTURE["devices"]:
        device = dev_reg.async_get_device_by_identifier(tuple(old["identifiers"][0]), "entry_home")
        assert device is not None
        assert device.config_entry_id == "entry_home"
    assert ir.async_get(hass).async_get_issue(DOMAIN, "entry_work_auth") is None


async def test_migration_keeps_a_disabled_location_disabled(
    hass: HomeAssistant, api: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-01T00:00:00+00:00")
    await setup_world(hass)
    _add_v1_entries(hass, disabled={"entry_work"})
    _rebuild_v1_registry(hass)
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    # What HA does to the registry of a disabled config entry.
    for entity in er.async_entries_for_config_entry(ent_reg, "entry_work"):
        ent_reg.async_update_entity(
            entity.entity_id, disabled_by=er.RegistryEntryDisabler.CONFIG_ENTRY
        )
    for device in dr.async_entries_for_config_entry(dev_reg, "entry_work"):
        dev_reg.async_update_device(device.id, disabled_by=dr.DeviceEntryDisabler.CONFIG_ENTRY)
    await _start(hass)

    work = [e for e in FIXTURE["entities"] if e["config_entry_id"] == "entry_work"]
    assert work
    for old in work:
        entry = ent_reg.async_get(old["entity_id"])
        assert entry is not None
        # Disabled through their device, as HA core's own migrations do, so turning the
        # location's device back on brings them all back.
        assert entry.disabled_by is er.RegistryEntryDisabler.DEVICE, old["entity_id"]
        assert hass.states.get(old["entity_id"]) is None
    device = dev_reg.async_get_device_by_identifier((DOMAIN, "zone_entry_work"), "entry_home")
    assert device is not None
    assert device.disabled_by is dr.DeviceEntryDisabler.USER
    home = ent_reg.async_get("sensor.fuel_near_home_best_e10_nearby")
    assert home is not None and home.disabled_by is None


async def test_migration_uses_saved_options_over_data(
    hass: HomeAssistant, api: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    """Version 1 read options before data, so the subentry keeps what users saw."""
    freezer.move_to("2026-12-01T00:00:00+00:00")
    await setup_world(hass)
    entries = _add_v1_entries(hass)
    hass.config_entries.async_update_entry(
        entries["entry_work"], options={"radius": 50, "fuel_types": ["3"]}
    )
    await _start(hass)
    work = hass.config_entries.async_entries(DOMAIN)[0].subentries["entry_work"].data
    assert work["radius"] == 50
    assert work["fuel_types"] == ["3"]


async def test_version_2_is_left_alone(
    hass: HomeAssistant, api: AiohttpClientMocker, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-01T00:00:00+00:00")
    await setup_world(hass)
    entry = MockConfigEntry(
        domain=DOMAIN, data={"subscriber_token": TOKEN}, version=2, minor_version=1
    )
    entry.add_to_hass(hass)
    await _start(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.config_entries.async_entries(DOMAIN) == [entry]
