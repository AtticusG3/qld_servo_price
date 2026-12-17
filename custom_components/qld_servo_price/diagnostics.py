"""Diagnostics download, with the token redacted."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import TOKEN
from .coordinator import QldFuelConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: QldFuelConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "entry": {
            "title": entry.title,
            "data": async_redact_data(dict(entry.data), {TOKEN}),
            "locations": [
                {"title": s.title, "subentry_id": s.subentry_id, "data": dict(s.data)}
                for s in coordinator.locations
            ],
        },
        "last_update_success": coordinator.last_update_success,
        "download": {
            "fetched_at": data.raw.fetched_at.isoformat(),
            "sites": len(data.raw.sites),
            "prices": len(data.raw.prices),
            "sites_preview": [
                {k: site.get(k) for k in ("S", "N", "P", "Lat", "Lng")}
                for site in data.raw.sites[:5]
            ],
        },
        "locations": {
            subentry_id: {
                "sites_in_range": len(view["sites"]),
                "cheapest_fuel_ids": sorted(view["local_cheapest"]),
            }
            for subentry_id, view in data.locations.items()
        },
    }
