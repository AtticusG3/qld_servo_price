"""Client for the Fuel Prices QLD direct API, with a short shared cache."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from aiohttp import ClientError, ClientSession
from homeassistant.util import dt as dt_util

from .const import CACHE_TTL, PRICES_URL, SITES_URL

REQUEST_TIMEOUT = 30


class QldFuelAuthError(Exception):
    """The API rejected the token."""


class QldFuelConnectionError(Exception):
    """The API could not be reached or returned an error."""


@dataclass(frozen=True, slots=True)
class RawPrices:
    """One download: every site and every price, as the API sent them."""

    sites: list[dict[str, Any]]
    prices: list[dict[str, Any]]
    fetched_at: datetime


async def _get_json(session: ClientSession, url: str, token: str) -> Any:
    headers = {"Authorization": f"FPDAPI SubscriberToken={token}"}
    async with session.get(url, headers=headers) as response:
        if response.status in (401, 403):
            raise QldFuelAuthError(f"API rejected the token (HTTP {response.status})")
        if response.status != 200:
            raise QldFuelConnectionError(f"API returned HTTP {response.status}")
        return await response.json()


async def async_validate_token(session: ClientSession, token: str) -> None:
    """Make one authenticated call; raise if the token or the API is no good."""
    try:
        async with asyncio.timeout(REQUEST_TIMEOUT):
            await _get_json(session, SITES_URL, token)
    except (ClientError, TimeoutError) as err:
        raise QldFuelConnectionError(str(err)) from err


class QldFuelApi:
    """Downloads the whole-of-Queensland feed and shares it between locations.

    Every location filters the same statewide download, so one fetch serves them all.
    A fetch inside CACHE_TTL of the last one reuses it, and the lock stops locations
    that refresh together from downloading the feed several times.
    """

    def __init__(self, session: ClientSession, token: str) -> None:
        self._session = session
        self._token = token
        self._lock = asyncio.Lock()
        self.last: RawPrices | None = None

    async def async_get(self) -> RawPrices:
        async with self._lock:
            now = dt_util.utcnow()
            if self.last is not None and now - self.last.fetched_at <= CACHE_TTL:
                return self.last
            try:
                async with asyncio.timeout(REQUEST_TIMEOUT):
                    sites, prices = await asyncio.gather(
                        _get_json(self._session, SITES_URL, self._token),
                        _get_json(self._session, PRICES_URL, self._token),
                    )
            except (ClientError, TimeoutError) as err:
                raise QldFuelConnectionError(str(err)) from err
            self.last = RawPrices(
                sites=sites.get("S", []), prices=prices.get("SitePrices", []), fetched_at=now
            )
            return self.last
