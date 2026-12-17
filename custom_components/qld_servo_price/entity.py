"""Shared entity base, device info and attribute helpers."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, FUEL_LABELS
from .coordinator import QldFuelCoordinator

MANUFACTURER = "Queensland fuel price API"
_EMPTY_VIEW: dict[str, Any] = {"sites": {}, "global_cheapest": {}, "local_cheapest": {}}


def remove_stale_entities(
    hass: HomeAssistant, entry_id: str, platform: str, active_unique_ids: set[str]
) -> None:
    """Drop this platform's registry entries that setup no longer creates.

    A location that loses a fuel, shrinks its radius or turns off map pins would
    otherwise leave its old entities behind as unavailable.
    """
    ent_reg = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(ent_reg, entry_id):
        if entity.domain == platform and entity.unique_id not in active_unique_ids:
            ent_reg.async_remove(entity.entity_id)


def fuel_label(fuel_id: str) -> str:
    return FUEL_LABELS.get(str(fuel_id), str(fuel_id))


def location_device_info(location: ConfigSubentry) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, f"zone_{location.subentry_id}")},
        name=location.title,
        manufacturer=MANUFACTURER,
        model="Local Zone Monitor",
        entry_type=DeviceEntryType.SERVICE,
    )


def statewide_device_info() -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, "qld_statewide_global")},
        name="QLD statewide prices",
        manufacturer=MANUFACTURER,
        model="Statewide monitor",
        entry_type=DeviceEntryType.SERVICE,
    )


def site_price(site: dict[str, Any], fuel_id: str) -> float | None:
    for price in site.get("prices", []):
        if str(price.get("FuelId")) == str(fuel_id):
            value = price.get("Price")
            return float(value) if value is not None else None
    return None


def station_site_attrs(
    view: dict[str, Any], site_id: str | None, station: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Station attributes for a best-price sensor.

    Uses the in-range site from `view` (which knows the distance) and falls back to the
    station record from the price feed, whose distance is unknown.
    """
    if site_id is None:
        return {"status": "Price found but site_id is missing"}
    site = view.get("sites", {}).get(str(site_id))
    if not site and station:
        site = {
            "name": station.get("name"),
            "address": station.get("address"),
            "postcode": station.get("postcode"),
            "latitude": station.get("latitude"),
            "longitude": station.get("longitude"),
            "distance": None,
        }
    if not site:
        return {"status": f"Site {site_id} not found in raw data"}
    lat, lon = site.get("latitude"), site.get("longitude")
    distance = site.get("distance")
    attrs: dict[str, Any] = {
        "station_name": site.get("name") or "Unknown",
        "address": f"{site.get('address', '')} {site.get('postcode', '')}".strip(),
        "latitude": lat,
        "longitude": lon,
        "distance_km": "N/A" if distance is None else distance,
    }
    if lat is not None and lon is not None:
        attrs["Location"] = f"{lat}, {lon}"
    return attrs


class QldFuelEntity(CoordinatorEntity[QldFuelCoordinator]):
    """An entity that belongs to one location subentry."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: QldFuelCoordinator, location: ConfigSubentry) -> None:
        super().__init__(coordinator)
        self.location = location
        self._attr_device_info = location_device_info(location)
        self._seen_view: dict[str, Any] | None = None

    @property
    def view(self) -> dict[str, Any]:
        """This location's sites in range and cheapest prices."""
        return self.coordinator.data.locations.get(self.location.subentry_id, _EMPTY_VIEW)

    @callback
    def _handle_coordinator_update(self) -> None:
        # The coordinator replaces a location's view only when that location changed
        # (new download, or its tracker moved), so another location's tracker moving
        # does not rewrite this entity or re-query its history.
        if self.view is self._seen_view:
            return
        self._seen_view = self.view
        self._location_updated()
        super()._handle_coordinator_update()

    def _location_updated(self) -> None:
        """Refresh anything derived from the view before the state is written."""

    async def async_added_to_hass(self) -> None:
        self._seen_view = self.view
        await super().async_added_to_hass()
