"""Turn a user's start/finish text into coordinates inside the USA.

Accepted inputs, cheapest first:
  * "40.7128,-74.0060"        -> parsed directly, no API call
  * "Dallas, TX" / "Dallas, Texas" -> offline Census gazetteer, no API call
  * anything else (an address, a ZIP code) -> one Nominatim call, cached
"""

import re
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from . import places
from .text import name_key, state_code


class GeocodingError(Exception):
    pass


@dataclass(frozen=True)
class Location:
    query: str
    label: str
    lat: float
    lon: float
    source: str  # "coordinates" | "census" | "nominatim"


_LATLON = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")

# Contiguous US, Alaska and Hawaii (loose boxes; good enough to reject obviously foreign points).
_US_BOXES = [(24.3, 49.5, -125.0, -66.8), (51.0, 71.5, -180.0, -129.0), (18.8, 22.4, -160.5, -154.7)]


def in_usa(lat: float, lon: float) -> bool:
    return any(s <= lat <= n and w <= lon <= e for s, n, w, e in _US_BOXES)


def geocode(query: str, counter: dict | None = None) -> Location:
    query = query.strip()
    if not query:
        raise GeocodingError("Location is empty.")

    if m := _LATLON.match(query):
        lat, lon = float(m.group(1)), float(m.group(2))
        if not in_usa(lat, lon):
            raise GeocodingError(f"'{query}' is not inside the USA.")
        return Location(query, f"{lat:.5f}, {lon:.5f}", lat, lon, "coordinates")

    if "," in query:
        city, _, state = query.rpartition(",")
        tokens = state.split()
        # "Dallas, Texas" or "Dallas, TX 75201"
        code = state_code(state) or (state_code(tokens[0]) if tokens else None)
        if code and (place := places.lookup(city, code)):
            return Location(query, f"{place.name}, {place.state}", place.lat, place.lon, "census")

    return _nominatim(query, counter)


def _nominatim(query: str, counter: dict | None) -> Location:
    cache_key = f"geocode:{name_key(query)}"
    if cached := cache.get(cache_key):
        return cached
    cfg = settings.FUEL_PLANNER
    if counter is not None:
        counter["geocoding_api_calls"] = counter.get("geocoding_api_calls", 0) + 1
    try:
        resp = requests.get(
            f"{cfg['NOMINATIM_URL']}/search",
            params={"q": query, "countrycodes": "us", "format": "json", "limit": 1},
            headers={"User-Agent": cfg["USER_AGENT"]},
            timeout=cfg["HTTP_TIMEOUT_SECONDS"],
        )
        resp.raise_for_status()
        results = resp.json()
    except requests.RequestException as exc:
        raise GeocodingError(f"Could not geocode '{query}': {exc}") from exc
    if not results:
        raise GeocodingError(f"Could not find '{query}' in the USA. Try 'City, ST' or 'lat,lng'.")
    hit = results[0]
    location = Location(query, hit["display_name"], float(hit["lat"]), float(hit["lon"]), "nominatim")
    cache.set(cache_key, location)
    return location
