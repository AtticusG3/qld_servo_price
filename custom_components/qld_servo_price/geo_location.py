"""Map pins: one geo_location entity per in-range station and fuel, when enabled."""

from __future__ import annotations

from typing import Any

from homeassistant.components.geo_location import GeolocationEvent
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN, ENABLE_GEO_ENTITIES, FUEL_TYPES, GEO_LOCATION_SOURCE
from .coordinator import QldFuelConfigEntry, QldFuelCoordinator
from .entity import QldFuelEntity, fuel_label, remove_stale_entities, site_price

PARALLEL_UPDATES = 0

FUEL_ICONS: dict[str, str] = {
    "12": "mdi:gas-station",
    "2": "mdi:gas-station-outline",
    "5": "mdi:gas-station",
    "8": "mdi:fire",
    "3": "mdi:barrel",
    "14": "mdi:barrel-outline",
    "4": "mdi:propane-tank",
    "19": "mdi:leaf",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: QldFuelConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    active: set[str] = set()
    for location in coordinator.locations:
        if not location.data.get(ENABLE_GEO_ENTITIES):
            continue
        fuels = [str(f) for f in location.data.get(FUEL_TYPES, [])]
        view = coordinator.data.locations[location.subentry_id]
        pins = [
            StationPin(coordinator, location, site_id, fuel_id)
            for site_id, site in view["sites"].items()
            for fuel_id in fuels
            if site_price(site, fuel_id) is not None
        ]
        active.update(p.unique_id for p in pins if p.unique_id)
        async_add_entities(pins, config_subentry_id=location.subentry_id)
    remove_stale_entities(hass, entry.entry_id, "geo_location", active)


class StationPin(QldFuelEntity, GeolocationEvent):
    """A station's price for one fuel, as a pin for the Map card."""

    _attr_translation_key = "station_map_pin"
    _attr_source = GEO_LOCATION_SOURCE
    _attr_unit_of_measurement = "km"

    def __init__(
        self, coordinator: QldFuelCoordinator, location: ConfigSubentry, site_id: str, fuel_id: str
    ) -> None:
        super().__init__(coordinator, location)
        self.site_id = site_id
        self.fuel_id = fuel_id
        self._attr_unique_id = f"{DOMAIN}_geo_{location.subentry_id}_{fuel_id}_{site_id}"
        self._attr_icon = FUEL_ICONS.get(fuel_id, "mdi:gas-station")
        self._set_name()

    @property
    def _site(self) -> dict[str, Any]:
        site: dict[str, Any] = self.view["sites"].get(self.site_id, {})
        return site

    def _set_name(self) -> None:
        price = site_price(self._site, self.fuel_id)
        self._attr_translation_placeholders = {
            "fuel_type": fuel_label(self.fuel_id),
            "price": "?" if price is None else f"{price:.1f}",
            "station": self._site.get("name") or "Unknown",
        }

    def _location_updated(self) -> None:
        self._set_name()

    def _float(self, key: str) -> float | None:
        # filter_to_location stores these as floats; a station that drops out of
        # range leaves an empty site, so the value is then None.
        value = self._site.get(key)
        return None if value is None else float(value)

    @property
    def latitude(self) -> float | None:
        return self._float("latitude")

    @property
    def longitude(self) -> float | None:
        return self._float("longitude")

    @property
    def distance(self) -> float | None:
        return self._float("distance")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        site = self._site
        price = site_price(site, self.fuel_id)
        cheapest = self.view["local_cheapest"].get(self.fuel_id)
        attrs: dict[str, Any] = {
            "fuel_id": self.fuel_id,
            "fuel_label": fuel_label(self.fuel_id),
            "station_name": site.get("name"),
            "address": f"{site.get('address', '')} {site.get('postcode', '')}".strip(),
        }
        if price is not None:
            attrs["price"] = price
            if cheapest is not None:
                attrs["price_delta_to_cheapest_in_zone"] = round(
                    price - float(cheapest["price"]), 1
                )
                attrs["cheapest_price_in_zone"] = cheapest["price"]
        return attrs
