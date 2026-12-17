"""Constants for QLD Service Station Prices."""

from datetime import timedelta

from homeassistant.const import Platform

DOMAIN = "qld_servo_price"

# Config entry (one per Home Assistant): the API token.
TOKEN = "subscriber_token"

# Location subentries: where to look and what to track.
SUBENTRY_LOCATION = "location"
LOCATION_ENTITY = "location_entity"
ZONE = "zone"
RADIUS = "radius"
FUEL_TYPES = "fuel_types"
ENABLE_GEO_ENTITIES = "enable_geo_entities"
# Last coordinates the setup or reconfigure flow resolved; used only when neither the
# tracker nor the zone has coordinates at refresh time.
LATITUDE = "latitude"
LONGITUDE = "longitude"

FUEL_LABELS: dict[str, str] = {
    "12": "E10",
    "2": "Unleaded 91",
    "5": "Unleaded 95",
    "8": "Unleaded 98",
    "3": "Diesel",
    "14": "Premium Diesel",
    "4": "LPG",
    "19": "E85",
}
DEFAULT_FUELS = ["12", "5", "3"]
DEFAULT_RADIUS_KM = 5

API_BASE = "https://fppdirectapi-prod.fuelpricesqld.com.au"
_REGION = "countryId=21&geoRegionLevel=3&geoRegionId=1"
SITES_URL = f"{API_BASE}/Subscriber/GetFullSiteDetails?{_REGION}"
PRICES_URL = f"{API_BASE}/Price/GetSitesPrices?{_REGION}"

# Poll period, internal on purpose: not offered in any flow.
UPDATE_INTERVAL = timedelta(hours=6)
# A refresh inside this window reuses the last download (API guidance: at most one call
# a minute), so repeated refresh_prices calls stay cheap.
CACHE_TTL = timedelta(minutes=5)

GEO_LOCATION_SOURCE = "qld_servo_price"

PLATFORMS = [Platform.SENSOR, Platform.GEO_LOCATION]
