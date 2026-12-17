"""One coordinator per config entry: fetch the statewide feed, filter it per location."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util.location import distance

from .api import QldFuelApi, QldFuelAuthError, QldFuelConnectionError, RawPrices
from .const import (
    DEFAULT_RADIUS_KM,
    DOMAIN,
    LATITUDE,
    LOCATION_ENTITY,
    LONGITUDE,
    RADIUS,
    SUBENTRY_LOCATION,
    TOKEN,
    UPDATE_INTERVAL,
    ZONE,
)

_LOGGER = logging.getLogger(__name__)

type QldFuelConfigEntry = ConfigEntry[QldFuelCoordinator]
type Coords = tuple[float | None, float | None]


@dataclass(slots=True)
class FuelData:
    """What the entities read: the download, statewide cheapest, and each location."""

    raw: RawPrices
    price_map: dict[str, list[dict[str, Any]]]
    global_cheapest: dict[str, dict[str, Any]]
    # subentry_id -> {"sites", "global_cheapest", "local_cheapest"}. A location's dict
    # is replaced, never mutated, so entities can tell when their location changed.
    locations: dict[str, dict[str, Any]] = field(default_factory=dict)


def state_coords(state: State | None) -> Coords:
    """A state's latitude and longitude as floats, or (None, None) if missing or not numbers."""
    if state is None:
        return None, None
    lat, lon = state.attributes.get("latitude"), state.attributes.get("longitude")
    if lat is None or lon is None:
        return None, None
    try:
        return float(lat), float(lon)
    except TypeError, ValueError:
        return None, None


def _coords_from_state(hass: HomeAssistant, entity_id: str | None) -> Coords:
    return state_coords(hass.states.get(entity_id) if entity_id else None)


def resolve_coords(hass: HomeAssistant, location: Mapping[str, Any]) -> Coords:
    """Tracker first, then the zone, then the coordinates saved when it was set up."""
    for key in (LOCATION_ENTITY, ZONE):
        lat, lon = _coords_from_state(hass, location.get(key))
        if lat is not None and lon is not None:
            return lat, lon
    lat = location.get(LATITUDE, hass.config.latitude)
    lon = location.get(LONGITUDE, hass.config.longitude)
    if lat is None or lon is None:
        return None, None
    try:
        return float(lat), float(lon)
    except TypeError, ValueError:
        return None, None


def _station(site: Mapping[str, Any], site_id: str, price: float) -> dict[str, Any]:
    return {
        "price": price,
        "site_id": site_id,
        "name": site.get("N"),
        "address": site.get("A"),
        "postcode": site.get("P"),
        "latitude": site.get("Lat"),
        "longitude": site.get("Lng"),
    }


def process_prices(
    raw: RawPrices,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
    """Prices per site in c/L, and the cheapest site in Queensland per fuel."""
    site_lookup = {str(s["S"]): s for s in raw.sites}
    price_map: dict[str, list[dict[str, Any]]] = {}
    global_cheapest: dict[str, dict[str, Any]] = {}
    for p in raw.prices:
        price_raw = p.get("Price")
        # The feed sends tenths of a cent; 9999 and similar mark "not sold".
        if price_raw is None or not (1 < price_raw < 9990):
            continue
        # One decimal place so recorder graphs don't show float noise.
        price = round(float(price_raw) / 10.0, 1)
        fuel_id, site_id = str(p.get("FuelId")), str(p.get("SiteId"))
        if fuel_id not in global_cheapest or price < global_cheapest[fuel_id]["price"]:
            global_cheapest[fuel_id] = _station(site_lookup.get(site_id, {}), site_id, price)
        price_map.setdefault(site_id, []).append(
            {"FuelId": fuel_id, "Price": price, "SiteId": site_id}
        )
    return price_map, global_cheapest


def filter_to_location(
    sites: list[dict[str, Any]],
    price_map: dict[str, list[dict[str, Any]]],
    global_cheapest: dict[str, dict[str, Any]],
    coords: Coords,
    radius_km: float,
) -> dict[str, Any]:
    """Sites within radius_km of coords, and the cheapest of them per fuel."""
    lat, lon = coords
    if lat is None or lon is None:
        return {"sites": {}, "global_cheapest": global_cheapest, "local_cheapest": {}}
    filtered: dict[str, Any] = {}
    local_cheapest: dict[str, dict[str, Any]] = {}
    for site in sites:
        site_id = str(site.get("S"))
        try:
            s_lat, s_lon = float(site["Lat"]), float(site["Lng"])
        except KeyError, TypeError, ValueError:
            continue
        metres = distance(lat, lon, s_lat, s_lon)
        if metres is None or (dist := metres / 1000) > radius_km:
            continue
        site_prices = price_map.get(site_id, [])
        stats = {}
        for p in site_prices:
            fuel_id, price = str(p["FuelId"]), p["Price"]
            cheapest = global_cheapest.get(fuel_id, {}).get("price", price)
            stats[fuel_id] = {"qld_delta": round(price - cheapest, 1)}
            if fuel_id not in local_cheapest or price < local_cheapest[fuel_id]["price"]:
                local_cheapest[fuel_id] = _station(site, site_id, price)
        filtered[site_id] = {
            "name": site.get("N"),
            "address": site.get("A"),
            "postcode": site.get("P"),
            "latitude": s_lat,
            "longitude": s_lon,
            "distance": round(dist, 1),
            "prices": site_prices,
            "stats": stats,
        }
    return {"sites": filtered, "global_cheapest": global_cheapest, "local_cheapest": local_cheapest}


class QldFuelCoordinator(DataUpdateCoordinator[FuelData]):
    """Downloads the feed every UPDATE_INTERVAL and works out each location's view.

    A tracked person or zone moving only refilters the cached download for the
    locations that use it; it never calls the API or moves the poll schedule.
    """

    config_entry: QldFuelConfigEntry

    def __init__(self, hass: HomeAssistant, entry: QldFuelConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
            always_update=False,
        )
        self.api = QldFuelApi(async_get_clientsession(hass), entry.data[TOKEN])
        self._coords: dict[str, Coords] = {}

    @property
    def locations(self) -> list[ConfigSubentry]:
        """Location subentries, in the order they were added."""
        return self.config_entry.get_subentries_of_type(SUBENTRY_LOCATION)

    async def _async_setup(self) -> None:
        tracked = sorted(
            {
                entity_id
                for location in self.locations
                for key in (LOCATION_ENTITY, ZONE)
                if (entity_id := location.data.get(key))
            }
        )
        if tracked:
            self.config_entry.async_on_unload(
                async_track_state_change_event(self.hass, tracked, self._async_tracked_moved)
            )

    async def _async_update_data(self) -> FuelData:
        try:
            raw = await self.api.async_get()
        except QldFuelAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except QldFuelConnectionError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="cannot_connect",
                translation_placeholders={"error": str(err)},
            ) from err
        if self.data is not None and raw is self.data.raw:
            return self.data  # cache hit: nothing new to work out
        price_map, global_cheapest = process_prices(raw)
        data = FuelData(raw=raw, price_map=price_map, global_cheapest=global_cheapest)
        for location in self.locations:
            data.locations[location.subentry_id] = self._filter(data, location)
        return data

    def _filter(self, data: FuelData, location: ConfigSubentry) -> dict[str, Any]:
        coords = resolve_coords(self.hass, location.data)
        self._coords[location.subentry_id] = coords
        radius = float(location.data.get(RADIUS, DEFAULT_RADIUS_KM))
        return filter_to_location(
            data.raw.sites, data.price_map, data.global_cheapest, coords, radius
        )

    @callback
    def _async_tracked_moved(self, event: Event[EventStateChangedData]) -> None:
        data: FuelData | None = self.data  # None until the first refresh lands
        if data is None:
            return
        moved = event.data["entity_id"]
        changed = False
        for location in self.locations:
            if moved not in (location.data.get(LOCATION_ENTITY), location.data.get(ZONE)):
                continue
            if resolve_coords(self.hass, location.data) == self._coords.get(location.subentry_id):
                continue
            data.locations[location.subentry_id] = self._filter(data, location)
            changed = True
        if changed:
            # Not async_set_updated_data: that would also push back the next poll.
            self.async_update_listeners()
