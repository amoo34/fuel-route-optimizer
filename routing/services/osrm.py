"""Client for the free OSRM routing API (https://project-osrm.org). One HTTP call per route."""

from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache


class RoutingError(Exception):
    """The routing service failed or returned something unusable."""


class NoRouteFound(RoutingError):
    """The service works, but there is no road route between the points (e.g. Hawaii)."""


@dataclass(frozen=True)
class Route:
    distance_miles: float
    duration_hours: float
    lats: list[float]
    lons: list[float]


METERS_PER_MILE = 1609.344


def get_route(start_lat, start_lon, end_lat, end_lon, counter: dict | None = None) -> Route:
    key = f"route:{start_lat:.5f},{start_lon:.5f}:{end_lat:.5f},{end_lon:.5f}"
    if cached := cache.get(key):
        return cached

    cfg = settings.FUEL_PLANNER
    url = f"{cfg['OSRM_URL']}/route/v1/driving/{start_lon:.6f},{start_lat:.6f};{end_lon:.6f},{end_lat:.6f}"
    if counter is not None:
        counter["routing_api_calls"] = counter.get("routing_api_calls", 0) + 1
    try:
        resp = requests.get(
            url,
            params={"overview": "full", "geometries": "geojson", "steps": "false"},
            headers={"User-Agent": cfg["USER_AGENT"]},
            timeout=cfg["HTTP_TIMEOUT_SECONDS"],
        )
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise RoutingError(f"Routing service unavailable: {exc}") from exc
    if data.get("code") in ("NoRoute", "NoSegment"):
        raise NoRouteFound("No drivable route between these two locations.")
    if data.get("code") != "Ok" or not data.get("routes"):
        raise RoutingError(f"No drivable route found ({data.get('code')}: {data.get('message', 'unknown')}).")

    best = data["routes"][0]
    coords = best["geometry"]["coordinates"]  # [[lon, lat], ...]
    route = Route(
        distance_miles=best["distance"] / METERS_PER_MILE,
        duration_hours=best["duration"] / 3600,
        lats=[c[1] for c in coords],
        lons=[c[0] for c in coords],
    )
    cache.set(key, route)
    return route
