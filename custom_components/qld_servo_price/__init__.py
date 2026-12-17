"""QLD Service Station Prices: one API token, any number of locations."""

from __future__ import annotations

import logging
from types import MappingProxyType

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN, PLATFORMS, SUBENTRY_LOCATION, TOKEN
from .coordinator import QldFuelConfigEntry, QldFuelCoordinator

_LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# Keys version 1 kept per entry that no longer mean anything.
_V1_DROPPED = {TOKEN, "is_master", "scan_interval"}


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    await _async_migrate_v1_entries(hass)

    async def refresh_prices(call: ServiceCall) -> None:
        failed = []
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            coordinator: QldFuelCoordinator = entry.runtime_data
            await coordinator.async_refresh()
            if not coordinator.last_update_success:
                failed.append(entry.title)
        if failed:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="refresh_prices_failed",
                translation_placeholders={"entry_ids": ", ".join(failed)},
            )

    hass.services.async_register(DOMAIN, "refresh_prices", refresh_prices)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: QldFuelConfigEntry) -> bool:
    coordinator = QldFuelCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # Adding, changing or removing a location changes which entities exist.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: QldFuelConfigEntry) -> None:
    hass.config_entries.async_schedule_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: QldFuelConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: QldFuelConfigEntry, device: dr.DeviceEntry
) -> bool:
    """Let the user delete a device only once no location uses it."""
    live = {f"zone_{subentry_id}" for subentry_id in entry.subentries}
    live.add("qld_statewide_global")
    return not any(
        identifier in live for domain, identifier in device.identifiers if domain == DOMAIN
    )


async def _async_migrate_v1_entries(hass: HomeAssistant) -> None:
    """Fold version 1 (one config entry per location) into one entry with subentries.

    Each old entry becomes a location subentry whose subentry_id is the old entry_id.
    Unique IDs and device identifiers were built from that ID, so every entity ID,
    its history and the dashboards that use it carry over unchanged.
    """
    old = [e for e in hass.config_entries.async_entries(DOMAIN) if e.version == 1]
    if not old:
        return
    # Keep the old master when it is enabled, else the first enabled entry.
    old.sort(key=lambda e: (e.disabled_by is not None, not e.data.get("is_master", False)))
    parent = old[0]
    all_disabled = all(e.disabled_by is not None for e in old)
    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)
    issues = ir.async_get(hass)

    for entry in old:
        settings = {**entry.data, **entry.options}  # v1 read options first
        location = ConfigSubentry(
            data=MappingProxyType({k: v for k, v in settings.items() if k not in _V1_DROPPED}),
            subentry_id=entry.entry_id,
            subentry_type=SUBENTRY_LOCATION,
            title=entry.title,
            unique_id=entry.unique_id,
        )
        hass.config_entries.async_add_subentry(parent, location)
        moving_from_disabled = entry.disabled_by is not None and not all_disabled

        for device in dr.async_entries_for_config_entry(dev_reg, entry.entry_id):
            statewide = (DOMAIN, "qld_statewide_global") in device.identifiers
            disabled = device.disabled_by
            if moving_from_disabled and disabled is dr.DeviceEntryDisabler.CONFIG_ENTRY:
                disabled = dr.DeviceEntryDisabler.USER
            dev_reg.async_update_device(
                device.id,
                new_config_entry_id=parent.entry_id,
                new_config_subentry_id=None if statewide else location.subentry_id,
                disabled_by=disabled,
            )
        for entity in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
            statewide = entity.unique_id.startswith((f"{DOMAIN}_global_", f"{DOMAIN}_tracked_"))
            disabled_by = entity.disabled_by
            if moving_from_disabled and disabled_by is er.RegistryEntryDisabler.CONFIG_ENTRY:
                # HA clears CONFIG_ENTRY on a move to an enabled entry. Disable through
                # the device (as core migrations do) so re-enabling it restores them.
                disabled_by = (
                    er.RegistryEntryDisabler.DEVICE
                    if entity.device_id
                    else er.RegistryEntryDisabler.USER
                )
            ent_reg.async_update_entity(
                entity.entity_id,
                config_entry_id=parent.entry_id,
                config_subentry_id=None if statewide else location.subentry_id,
                disabled_by=disabled_by,
            )
        for kind in ("auth", "connectivity"):
            issues.async_delete(DOMAIN, f"{entry.entry_id}_{kind}")
        if entry is not parent:
            await hass.config_entries.async_remove(entry.entry_id)

    hass.config_entries.async_update_entry(
        parent,
        title="QLD Service Station Prices",
        data={TOKEN: parent.data[TOKEN]},
        options={},
        unique_id=None,
        version=2,
        minor_version=1,
    )
    _LOGGER.info("Moved %s locations into one QLD Service Station Prices entry", len(old))
