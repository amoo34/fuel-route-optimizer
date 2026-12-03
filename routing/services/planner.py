"""Orchestrates one trip plan: geocode -> one routing call -> match stations -> optimise stops."""

import time

import numpy as np
from django.conf import settings
from django.core.cache import cache
from scipy.spatial import cKDTree

from .geo import chord_to_miles, miles_to_chord, resample_polyline, to_unit_vectors
from .geocoding import geocode
from .optimizer import Candidate, plan_fuel_stops
from .osrm import get_route
from .stations import get_station_index

SAMPLE_STEP_MILES = 0.5  # route resolution for station matching
START_PRICE_MILES = 25  # the starting tank is priced at the cheapest station this close to the start
MAP_STEP_MILES = 2.0  # route resolution returned to clients (keeps the payload small)


def plan_trip(start: str, finish: str, stop_penalty: float | None = None) -> dict:
    """Return the full JSON-ready plan. Identical requests are served from cache."""
    cfg = settings.FUEL_PLANNER
    if stop_penalty is None:
        stop_penalty = cfg["STOP_PENALTY_USD"]
    cache_key = f"plan:{' '.join(start.lower().split())}|{' '.join(finish.lower().split())}|{stop_penalty:g}"
    t0 = time.perf_counter()
    if cached := cache.get(cache_key):
        meta = {"cached": True, "routing_api_calls": 0, "geocoding_api_calls": 0}
        meta["compute_ms"] = round((time.perf_counter() - t0) * 1000)
        return {**cached, "meta": {**cached["meta"], **meta}}

    calls: dict[str, int] = {"routing_api_calls": 0, "geocoding_api_calls": 0}

    origin = geocode(start, calls)
    destination = geocode(finish, calls)
    route = get_route(origin.lat, origin.lon, destination.lat, destination.lon, calls)

    # 1. Resample the route and scale our geometric length to the router's official distance.
    lat, lon, miles = resample_polyline(route.lats, route.lons, SAMPLE_STEP_MILES)
    scale = route.distance_miles / miles[-1] if miles[-1] > 0 else 1.0
    miles = miles * scale

    # 2. Stations whose town lies within the corridor, positioned at their nearest route point.
    index = get_station_index()
    candidates = []
    if len(index):
        tree = cKDTree(to_unit_vectors(lat, lon))
        chord, nearest = tree.query(index.xyz, distance_upper_bound=miles_to_chord(cfg["CORRIDOR_MILES"]))
        on_route = np.flatnonzero(np.isfinite(chord))
        off_route = chord_to_miles(chord[on_route])
        candidates = [
            Candidate(mile=float(miles[nearest[s]]), price=float(index.prices[s]), ref=(int(s), float(off)))
            for s, off in zip(on_route, off_route)
        ]

    # 3. Cheapest set of stops.
    purchases = plan_fuel_stops(
        candidates,
        route_miles=route.distance_miles,
        range_miles=cfg["VEHICLE_RANGE_MILES"],
        mpg=cfg["MILES_PER_GALLON"],
        stop_penalty=stop_penalty,
    )

    stops = []
    for n, p in enumerate(purchases, start=1):
        s, off = p.candidate.ref
        stops.append(
            {
                "stop": n,
                "opis_id": int(index.ids[s]),
                "name": index.names[s],
                "address": index.addresses[s],
                "city": index.cities[s],
                "state": index.states[s],
                "location": {"lat": round(float(index.lat[s]), 5), "lng": round(float(index.lon[s]), 5)},
                "mile_marker": round(p.candidate.mile, 1),
                "miles_off_route": round(off, 1),
                "price_per_gallon": round(p.candidate.price, 3),
                "fuel_on_arrival_miles": round(max(p.arrival_range_miles, 0.0), 1),
                "gallons": round(p.gallons, 2),
                "cost": round(p.cost, 2),
            }
        )

    map_lat, map_lon, _ = resample_polyline(route.lats, route.lons, MAP_STEP_MILES)
    total_cost = sum(p.cost for p in purchases)
    gallons_bought = sum(p.gallons for p in purchases)
    gallons_used = route.distance_miles / cfg["MILES_PER_GALLON"]
    starting_fuel = _price_starting_fuel(candidates, max(gallons_used - gallons_bought, 0.0), index)
    trip_cost = None if starting_fuel["cost"] is None else round(total_cost + starting_fuel["cost"], 2)

    result = {
        "start": _location_json(origin),
        "finish": _location_json(destination),
        "summary": {
            "distance_miles": round(route.distance_miles, 1),
            "drive_time_hours": round(route.duration_hours, 2),
            "fuel_stops": len(stops),
            "gallons_used": round(gallons_used, 2),
            "gallons_purchased": round(gallons_bought, 2),
            "total_fuel_cost": round(total_cost, 2),
            "total_trip_fuel_cost": trip_cost,
            "average_price_paid": round(total_cost / gallons_bought, 3) if gallons_bought else None,
        },
        "starting_fuel": starting_fuel,
        "fuel_stops": stops,
        "route": {
            "type": "Feature",
            "properties": {"name": f"{origin.label} to {destination.label}"},
            "geometry": {
                "type": "LineString",
                "coordinates": [[round(x, 5), round(y, 5)] for x, y in zip(map_lon, map_lat)],
            },
        },
        "assumptions": {
            "vehicle_range_miles": cfg["VEHICLE_RANGE_MILES"],
            "miles_per_gallon": cfg["MILES_PER_GALLON"],
            "starts_with_full_tank": True,
            "station_corridor_miles": cfg["CORRIDOR_MILES"],
            "stop_penalty_usd": stop_penalty,
            "note": (
                "The vehicle leaves with a full tank, so total_fuel_cost is what is spent at the stops "
                "listed; it buys only what it needs to finish. total_trip_fuel_cost also prices the "
                "starting fuel the trip uses (see starting_fuel). Stops minimise fuel cost plus "
                "stop_penalty_usd per stop (not included in total_fuel_cost). Stations are placed at "
                "their town centre."
            ),
        },
        "meta": {
            "stations_on_route": len(candidates),
            "routing_api_calls": calls["routing_api_calls"],
            "geocoding_api_calls": calls["geocoding_api_calls"],
            "cached": False,
            "compute_ms": round((time.perf_counter() - t0) * 1000),
        },
    }
    cache.set(cache_key, result)
    return result


def _price_starting_fuel(candidates, gallons: float, index) -> dict:
    """Price the fuel burned from the starting tank, as if bought near the start.

    Uses the cheapest station in the first START_PRICE_MILES, else the first one on the route.
    """
    nearby = [c for c in candidates if c.mile <= START_PRICE_MILES]
    if nearby:
        station = min(nearby, key=lambda c: (c.price, c.mile))
    else:
        station = min(candidates, key=lambda c: (c.mile, c.price), default=None)
    fuel = {"gallons": round(gallons, 2), "price_per_gallon": None, "cost": None, "priced_at": None}
    if station:
        s, _ = station.ref
        fuel["price_per_gallon"] = round(station.price, 3)
        fuel["cost"] = round(gallons * station.price, 2)
        fuel["priced_at"] = {
            "opis_id": int(index.ids[s]),
            "name": index.names[s],
            "city": index.cities[s],
            "state": index.states[s],
            "mile_marker": round(station.mile, 1),
        }
    return fuel


def _location_json(loc):
    return {"query": loc.query, "label": loc.label, "lat": round(loc.lat, 5), "lng": round(loc.lon, 5), "geocoder": loc.source}
