"""Config flow: one entry for the API token, one subentry per location."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, override

import probatio as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import QldFuelAuthError, QldFuelConnectionError, async_validate_token
from .const import (
    DEFAULT_FUELS,
    DEFAULT_RADIUS_KM,
    DOMAIN,
    ENABLE_GEO_ENTITIES,
    FUEL_LABELS,
    FUEL_TYPES,
    LATITUDE,
    LOCATION_ENTITY,
    LONGITUDE,
    RADIUS,
    SUBENTRY_LOCATION,
    TOKEN,
    ZONE,
)

TOKEN_SCHEMA = vol.Schema({vol.Required(TOKEN): str})


async def _check_token(hass: HomeAssistant, token: str) -> str | None:
    """Return an error key, or None when the token works."""
    try:
        await async_validate_token(async_get_clientsession(hass), token)
    except QldFuelAuthError:
        return "invalid_auth"
    except QldFuelConnectionError:
        return "cannot_connect"
    return None


class QldFuelConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add the API token. Locations are added afterwards as subentries."""

    VERSION = 2
    MINOR_VERSION = 1

    @classmethod
    @callback
    @override
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_LOCATION: LocationSubentryFlow}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if not (error := await _check_token(self.hass, user_input[TOKEN])):
                return self.async_create_entry(
                    title="QLD Service Station Prices", data={TOKEN: user_input[TOKEN]}
                )
            errors["base"] = error
        return self.async_show_form(step_id="user", data_schema=TOKEN_SCHEMA, errors=errors)

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            if not (error := await _check_token(self.hass, user_input[TOKEN])):
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(), data_updates={TOKEN: user_input[TOKEN]}
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=TOKEN_SCHEMA, errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Replace the token without waiting for it to fail."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if not (error := await _check_token(self.hass, user_input[TOKEN])):
                return self.async_update_reload_and_abort(
                    self._get_reconfigure_entry(), data_updates={TOKEN: user_input[TOKEN]}
                )
            errors["base"] = error
        return self.async_show_form(step_id="reconfigure", data_schema=TOKEN_SCHEMA, errors=errors)


def _tracker_options(hass: HomeAssistant, current: str | None) -> list[selector.SelectOptionDict]:
    """People, trackers and sensors that report coordinates, for the dropdown."""
    options = [
        selector.SelectOptionDict(value=state.entity_id, label=state.name)
        for state in hass.states.async_all(("person", "device_tracker", "sensor"))
        if state.attributes.get("latitude") is not None
        and state.attributes.get("longitude") is not None
    ]
    options.sort(key=lambda o: o["label"].lower())
    if current and all(o["value"] != current for o in options):
        options.append(selector.SelectOptionDict(value=current, label=current))
    return options


def _location_schema(hass: HomeAssistant, current: Mapping[str, Any]) -> vol.Schema:
    tracker = current.get(LOCATION_ENTITY)
    tracker_key = (
        vol.Optional(LOCATION_ENTITY, default=tracker) if tracker else vol.Optional(LOCATION_ENTITY)
    )
    fuel_options = [selector.SelectOptionDict(value=k, label=v) for k, v in FUEL_LABELS.items()]
    return vol.Schema(
        {
            tracker_key: selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=_tracker_options(hass, tracker),
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Required(ZONE, default=current.get(ZONE, "zone.home")): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="zone")
            ),
            vol.Required(
                RADIUS, default=current.get(RADIUS, DEFAULT_RADIUS_KM)
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=100, step=1, unit_of_measurement="km")
            ),
            vol.Required(
                FUEL_TYPES, default=current.get(FUEL_TYPES, DEFAULT_FUELS)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=fuel_options, multiple=True)
            ),
            vol.Optional(
                ENABLE_GEO_ENTITIES, default=current.get(ENABLE_GEO_ENTITIES, False)
            ): selector.BooleanSelector(),
        }
    )


def _resolve(
    hass: HomeAssistant, user_input: Mapping[str, Any], errors: dict[str, str]
) -> tuple[float, float, str] | None:
    """Coordinates and a display name: from the tracker if chosen, else the zone."""
    if tracker := user_input.get(LOCATION_ENTITY):
        state = hass.states.get(tracker)
        if state is None:
            errors[LOCATION_ENTITY] = "location_entity_not_found"
        elif (lat := state.attributes.get("latitude")) is None or (
            lon := state.attributes.get("longitude")
        ) is None:
            errors[LOCATION_ENTITY] = "location_entity_missing_coordinates"
        else:
            return float(lat), float(lon), state.name
    zone = hass.states.get(user_input[ZONE])
    if zone is None or zone.attributes.get("latitude") is None:
        errors[ZONE] = "zone_not_found"
        return None
    if errors:
        return None
    return float(zone.attributes["latitude"]), float(zone.attributes["longitude"]), zone.name


def _location_unique_id(user_input: Mapping[str, Any]) -> str:
    if tracker := user_input.get(LOCATION_ENTITY):
        return f"location:{tracker}"
    return f"zone:{user_input[ZONE]}"


class LocationSubentryFlow(ConfigSubentryFlow):
    """Add or change one location: tracker or zone, radius, fuels, map pins."""

    def _check_loaded(self) -> SubentryFlowResult | None:
        if self._get_entry().state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")
        return None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        if aborted := self._check_loaded():
            return aborted
        errors: dict[str, str] = {}
        if user_input is not None and (found := _resolve(self.hass, user_input, errors)):
            lat, lon, name = found
            return self.async_create_entry(
                title=f"Fuel near {name}",
                data={**user_input, LATITUDE: lat, LONGITUDE: lon},
                unique_id=_location_unique_id(user_input),
            )
        return self.async_show_form(
            step_id="user",
            data_schema=_location_schema(self.hass, user_input or {}),
            errors=errors,
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        if aborted := self._check_loaded():
            return aborted
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None and (found := _resolve(self.hass, user_input, errors)):
            lat, lon, name = found
            return self.async_update_and_abort(
                self._get_entry(),
                subentry,
                title=f"Fuel near {name}",
                data={**user_input, LATITUDE: lat, LONGITUDE: lon},
                unique_id=_location_unique_id(user_input),
            )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_location_schema(self.hass, user_input or subentry.data),
            errors=errors,
        )
