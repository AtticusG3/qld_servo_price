"""Fictional Queensland fuel price API payload and fixture entries for the tests.

Every station, price and coordinate here is made up. Prices are in tenths of a cent,
as the API sends them.
"""

from __future__ import annotations

from typing import Any

BASE = "https://fppdirectapi-prod.fuelpricesqld.com.au"
SITES_URL = f"{BASE}/Subscriber/GetFullSiteDetails?countryId=21&geoRegionLevel=3&geoRegionId=1"
PRICES_URL = f"{BASE}/Price/GetSitesPrices?countryId=21&geoRegionLevel=3&geoRegionId=1"

HOME = (-27.47, 153.02)
WORK = (-27.60, 153.12)
PERSON = (-27.48, 153.03)


def _site(
    sid: int, name: str, lat: float | None, lng: float | None, pc: str = "4000"
) -> dict[str, Any]:
    return {"S": sid, "N": name, "A": f"{sid} Example St", "P": pc, "Lat": lat, "Lng": lng}


SITES: dict[str, Any] = {
    "S": [
        _site(1, "Alpha Fuel", -27.470, 153.020),
        _site(2, "Bravo Servo", -27.480, 153.030),
        _site(3, "Charlie Gas", -27.500, 153.000),
        _site(4, "Delta Diesel", -27.430, 153.050),
        _site(5, "Echo Express", -27.560, 153.100),
        _site(6, "Far North Fuel", -16.900, 145.700, "4870"),
        _site(7, "No Coords Servo", None, None),
        _site(8, "Work Fuel", -27.600, 153.120, "4122"),
    ]
}

_RAW = [
    (1, 12, 1859),
    (1, 5, 1999),
    (1, 3, 1899),
    (1, 8, 9999),
    (2, 12, 1799),
    (2, 3, 1949),
    (2, 14, None),
    (3, 12, 1829),
    (3, 5, 2019),
    (3, 4, 1099),
    (3, 19, 1),
    (4, 3, 1859),
    (4, 12, 1789),
    (5, 12, 1779),
    (6, 12, 1699),
    (6, 3, 1799),
    (7, 12, 1500),
    (8, 12, 1809),
    (8, 5, 1979),
    (99, 12, 1600),
]
PRICES: dict[str, Any] = {
    "SitePrices": [
        {
            "SiteId": s,
            "FuelId": f,
            "CollectionMethod": "T",
            "TransactionDateUtc": "2026-11-30T22:00:00",
            "Price": p,
        }
        for s, f, p in _RAW
    ]
}

TOKEN = "fictional-token"


def v1_entry_data(
    *,
    zone: str,
    radius: float,
    fuels: list[str],
    master: bool,
    geo: bool = False,
    location_entity: str | None = None,
    lat: float = HOME[0],
    lon: float = HOME[1],
) -> dict[str, Any]:
    """Config entry data as version 1 (one entry per location) stored it."""
    data: dict[str, Any] = {
        "subscriber_token": TOKEN,
        "zone": zone,
        "radius": radius,
        "fuel_types": fuels,
        "enable_geo_entities": geo,
        "is_master": master,
        "latitude": lat,
        "longitude": lon,
    }
    if location_entity:
        data["location_entity"] = location_entity
    return data


# Scenarios: (entry_id, unique_id, title, data). The first entry of each is the master.
SCENARIOS: dict[str, list[tuple[str, str, str, dict[str, Any]]]] = {
    "single_home": [
        (
            "entry_home",
            "zone:zone.home",
            "Fuel near Home",
            v1_entry_data(zone="zone.home", radius=5, fuels=["12", "5", "3"], master=True),
        ),
    ],
    "three_locations_with_map": [
        (
            "entry_home",
            "zone:zone.home",
            "Fuel near Home",
            v1_entry_data(zone="zone.home", radius=5, fuels=["12", "3"], master=True),
        ),
        (
            "entry_work",
            "zone:zone.work",
            "Fuel near Work",
            v1_entry_data(
                zone="zone.work",
                radius=3,
                fuels=["12", "5"],
                master=False,
                geo=True,
                lat=WORK[0],
                lon=WORK[1],
            ),
        ),
        (
            "entry_alex",
            "location:person.alex",
            "Fuel near Alex",
            v1_entry_data(
                zone="zone.home",
                radius=2,
                fuels=["12"],
                master=False,
                location_entity="person.alex",
            ),
        ),
    ],
    "fallback_to_stored_coords": [
        (
            "entry_fallback",
            "location:device_tracker.no_gps",
            "Fuel near Nowhere",
            v1_entry_data(
                zone="zone.gone",
                radius=1,
                fuels=["12", "4"],
                master=True,
                location_entity="device_tracker.no_gps",
            ),
        ),
    ],
    "nothing_in_range": [
        (
            "entry_e85",
            "zone:zone.home",
            "Fuel near Home",
            v1_entry_data(zone="zone.home", radius=1, fuels=["19"], master=True),
        ),
    ],
}
