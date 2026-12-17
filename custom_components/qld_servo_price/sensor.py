"""Sensors: per-station prices, best prices per location, statewide summaries."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.recorder import history
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.recorder import get_instance
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DEFAULT_RADIUS_KM, DOMAIN, FUEL_TYPES, LOCATION_ENTITY, RADIUS, ZONE
from .coordinator import QldFuelConfigEntry, QldFuelCoordinator
from .entity import (
    QldFuelEntity,
    fuel_label,
    remove_stale_entities,
    site_price,
    statewide_device_info,
    station_site_attrs,
)

_LOGGER = logging.getLogger(__name__)
PARALLEL_UPDATES = 0
UNIT = "¢/L"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: QldFuelConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    active: set[str] = set()
    all_fuels: list[str] = []
    for location in coordinator.locations:
        fuels = [str(f) for f in location.data.get(FUEL_TYPES, [])]
        all_fuels += [f for f in fuels if f not in all_fuels]
        view = coordinator.data.locations[location.subentry_id]
        entities: list[SensorEntity] = [
            FuelPriceSensor(coordinator, location, site_id, fuel_id)
            for site_id, site in view["sites"].items()
            for fuel_id in fuels
            if site_price(site, fuel_id) is not None
        ]
        for fuel_id in fuels:
            entities.append(BestNearbySensor(coordinator, location, fuel_id))
            entities.append(BestInZoneSensor(coordinator, location, fuel_id))
        entities.append(LastApiResponseSensor(coordinator, location))
        active.update(e.unique_id for e in entities if e.unique_id)
        async_add_entities(entities, config_subentry_id=location.subentry_id)

    statewide: list[SensorEntity] = [StatewideBestSensor(coordinator, f) for f in all_fuels]
    statewide += [TrackedAreasBestSensor(coordinator, f) for f in all_fuels]
    active.update(e.unique_id for e in statewide if e.unique_id)
    remove_stale_entities(hass, entry.entry_id, "sensor", active)
    async_add_entities(statewide)


class _PriceSensor(SensorEntity):
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UNIT
    _attr_suggested_display_precision = 1


class FuelPriceSensor(QldFuelEntity, _PriceSensor):
    """One station's price for one fuel, with 7- and 14-day lows from the recorder."""

    _attr_translation_key = "station_fuel_price"

    def __init__(
        self, coordinator: QldFuelCoordinator, location: ConfigSubentry, site_id: str, fuel_id: str
    ) -> None:
        super().__init__(coordinator, location)
        self.site_id = site_id
        self.fuel_id = fuel_id
        self._attr_unique_id = f"{DOMAIN}_{location.subentry_id}_{fuel_id}_{site_id}"
        self._history: dict[str, Any] = {}
        self._set_name()

    @property
    def _site(self) -> dict[str, Any]:
        site: dict[str, Any] = self.view["sites"].get(self.site_id, {})
        return site

    def _set_name(self) -> None:
        self._attr_translation_placeholders = {
            "station": self._site.get("name") or "Unknown",
            "fuel_type": fuel_label(self.fuel_id),
        }

    @property
    def native_value(self) -> float | None:
        return site_price(self._site, self.fuel_id)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        site = self._site
        lat, lon = site.get("latitude"), site.get("longitude")
        attrs: dict[str, Any] = {
            "address": f"{site.get('address')} {site.get('postcode')}".strip(),
            "latitude": lat,
            "longitude": lon,
            "distance": f"{site.get('distance')} km",
            "fuel_id": self.fuel_id,
            "difference_to_qld_cheapest": site.get("stats", {})
            .get(self.fuel_id, {})
            .get("qld_delta", 0),
        }
        if lat is not None and lon is not None:
            attrs["Location"] = f"{lat}, {lon}"
        attrs.update(self._history)
        return attrs

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        await self._async_update_history()

    def _location_updated(self) -> None:
        self._set_name()
        self.hass.async_create_task(self._async_update_history())

    async def _async_update_history(self) -> None:
        """7- and 14-day low and average, from this sensor's own recorded states."""
        if self.hass.is_stopping:
            return
        now = dt_util.utcnow()
        try:
            states = await get_instance(self.hass).async_add_executor_job(
                history.get_significant_states,
                self.hass,
                now - timedelta(days=14),
                None,
                [self.entity_id],
            )
        except (AttributeError, ValueError) as err:
            _LOGGER.debug("No history for %s: %s", self.entity_id, err)
            self.async_write_ha_state()
            return
        points: list[tuple[float, datetime]] = []
        for state in states.get(self.entity_id, []):
            if not isinstance(state, State):
                continue
            try:
                points.append((float(state.state), state.last_changed))
            except ValueError:
                continue
        result: dict[str, Any] = {}
        for days, recent in (
            (7, [p for p in points if p[1] > now - timedelta(days=7)]),
            (14, points),
        ):
            if not recent:
                continue
            low = min(p[0] for p in recent)
            low_at = max(p[1] for p in recent if p[0] == low)
            result[f"{days}_day_low"] = f"{low} {UNIT}"
            result[f"{days}_day_average"] = (
                f"{round(sum(p[0] for p in recent) / len(recent), 1)} {UNIT}"
            )
            result[f"days_since_{days}_day_low"] = f"{(now - low_at).days} days"
        self._history = result
        self.async_write_ha_state()


class _LocationBest(QldFuelEntity, _PriceSensor):
    """Cheapest in-range station for one fuel at one location."""

    def __init__(
        self, coordinator: QldFuelCoordinator, location: ConfigSubentry, fuel_id: str
    ) -> None:
        super().__init__(coordinator, location)
        self.fuel_id = fuel_id

    @property
    def _station(self) -> dict[str, Any] | None:
        station: dict[str, Any] | None = self.view["local_cheapest"].get(self.fuel_id)
        return station

    @property
    def native_value(self) -> float | None:
        station = self._station
        return None if station is None else round(float(station["price"]), 1)


class BestNearbySensor(_LocationBest):
    _attr_translation_key = "best_price_nearby"

    def __init__(
        self, coordinator: QldFuelCoordinator, location: ConfigSubentry, fuel_id: str
    ) -> None:
        super().__init__(coordinator, location, fuel_id)
        self._attr_unique_id = f"{DOMAIN}_nearby_{location.subentry_id}_{fuel_id}"
        self._attr_translation_placeholders = {"fuel_type": fuel_label(fuel_id)}

    def _search_attrs(self) -> dict[str, Any]:
        return {
            "search_radius_km": float(self.location.data.get(RADIUS, DEFAULT_RADIUS_KM)),
            "source_tracker": self.location.data.get(LOCATION_ENTITY),
        }

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        station = self._station
        if not station:
            return {
                "fuel_id": self.fuel_id,
                **self._search_attrs(),
                "reason": "no_stations_in_range",
            }
        attrs = station_site_attrs(self.view, station.get("site_id"), station)
        if "status" in attrs:
            return attrs
        unique_id = f"{DOMAIN}_{self.location.subentry_id}_{self.fuel_id}_{station['site_id']}"
        attrs.update(self._search_attrs())
        attrs["station_entity_id"] = er.async_get(self.hass).async_get_entity_id(
            "sensor", DOMAIN, unique_id
        )
        attrs["reason"] = "ok"
        return attrs


class BestInZoneSensor(_LocationBest):
    """Same price as BestNearbySensor, named after the zone. Off by default."""

    _attr_translation_key = "best_price_local"
    _attr_entity_registry_enabled_default = False

    def __init__(
        self, coordinator: QldFuelCoordinator, location: ConfigSubentry, fuel_id: str
    ) -> None:
        super().__init__(coordinator, location, fuel_id)
        self._attr_unique_id = f"{DOMAIN}_local_{location.subentry_id}_{fuel_id}"
        self._set_name()

    def _set_name(self) -> None:
        state = self.coordinator.hass.states.get(self.location.data.get(ZONE, "zone.home"))
        self._attr_translation_placeholders = {
            "fuel_type": fuel_label(self.fuel_id),
            "zone": state.name if state else "Home",
        }

    def _location_updated(self) -> None:
        self._set_name()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        station = self._station
        if not station:
            return {"status": f"No data for fuel_id {self.fuel_id} in local"}
        return station_site_attrs(self.view, station.get("site_id"), station)


class LastApiResponseSensor(QldFuelEntity, SensorEntity):
    """When the shared API download last succeeded. Diagnostic, off by default."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_translation_key = "last_api_response"
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: QldFuelCoordinator, location: ConfigSubentry) -> None:
        super().__init__(coordinator, location)
        self._attr_unique_id = f"{DOMAIN}_{location.subentry_id}_last_api_response"

    @property
    def native_value(self) -> datetime:
        return self.coordinator.data.raw.fetched_at

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"last_update_success": self.coordinator.last_update_success}


class _StatewideSensor(CoordinatorEntity[QldFuelCoordinator], _PriceSensor):
    """Summary across Queensland. Diagnostic, off by default, on the statewide device."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: QldFuelCoordinator, fuel_id: str) -> None:
        super().__init__(coordinator)
        self.fuel_id = fuel_id
        self._attr_device_info = statewide_device_info()
        self._attr_translation_placeholders = {"fuel_type": fuel_label(fuel_id)}

    _scope = ""

    def _best(self) -> dict[str, Any] | None:  # pragma: no cover - always overridden
        return None

    @property
    def native_value(self) -> float | None:
        station = self._best()
        return None if station is None else round(float(station["price"]), 1)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        station = self._best()
        if not station:
            return {"status": f"No data for fuel_id {self.fuel_id} in {self._scope}"}
        # Distance is measured from the first location, as it always has been.
        first = next(iter(self.coordinator.data.locations.values()), {})
        return station_site_attrs(first, station.get("site_id"), station)


class StatewideBestSensor(_StatewideSensor):
    _attr_translation_key = "best_price_global"
    _scope = "global"

    def __init__(self, coordinator: QldFuelCoordinator, fuel_id: str) -> None:
        super().__init__(coordinator, fuel_id)
        self._attr_unique_id = f"{DOMAIN}_global_{fuel_id}"

    def _best(self) -> dict[str, Any] | None:
        station: dict[str, Any] | None = self.coordinator.data.global_cheapest.get(self.fuel_id)
        return station


class TrackedAreasBestSensor(_StatewideSensor):
    _attr_translation_key = "best_price_all_tracked"
    _scope = "all_tracked"

    def __init__(self, coordinator: QldFuelCoordinator, fuel_id: str) -> None:
        super().__init__(coordinator, fuel_id)
        self._attr_unique_id = f"{DOMAIN}_tracked_{fuel_id}"

    def _best(self) -> dict[str, Any] | None:
        best: dict[str, Any] | None = None
        for view in self.coordinator.data.locations.values():
            station = view["local_cheapest"].get(self.fuel_id)
            if station and (best is None or float(station["price"]) < float(best["price"])):
                best = station
        return best
