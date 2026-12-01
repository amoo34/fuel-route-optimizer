# Fuel Route Optimizer

A Django 6.1 + DRF API. You give it two US locations, and it returns the driving route, a map, the cheapest places to refuel along the way, and the total fuel cost. The vehicle has a 500-mile range and gets 10 mpg.

```
GET /api/route/?start=New York, NY&finish=Los Angeles, CA
```

- **One routing API call per trip.** Repeats and the map page are served from cache, with zero calls.
- **About 2 s for a new trip and under 10 ms for a repeat.** Nearly all of the 2 s is the free OSRM server. The planning itself takes about 100 ms.
- **The stops are exactly optimal.** They come from a dynamic programme, not a heuristic, and a unit test checks it against brute force.

![Map of New York to Los Angeles with six fuel stops](docs/map.png)

## Quick start

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_fuel_stations      # imports data/fuel-prices.csv, offline, ~1 s
python manage.py runserver
```

Then try `http://127.0.0.1:8000/api/route/?start=Chicago, IL&finish=Houston, TX`, or import `postman_collection.json` into Postman.

Run the tests with `python manage.py test routing`.

## API

### `GET /api/route/` or `POST /api/route/` (JSON body)

| Param | Example | Notes |
|---|---|---|
| `start` | `New York, NY` | `City, ST`, `City, State`, `lat,lng`, or any US address |
| `finish` | `Los Angeles, CA` | same |
| `stop_penalty` | `5` | Optional. Dollars "charged" per stop when choosing stops (default 5). `0` = cheapest fuel no matter how many stops. |

Real response for New York to Los Angeles (route coordinates trimmed):

```json
{
  "map_url": "http://127.0.0.1:8000/api/route/map/?start=New+York%2C+NY&finish=Los+Angeles%2C+CA&stop_penalty=5",
  "start":  { "label": "New York, NY",    "lat": 40.66, "lng": -73.94,  "geocoder": "census" },
  "finish": { "label": "Los Angeles, CA", "lat": 34.02, "lng": -118.41, "geocoder": "census" },
  "summary": {
    "distance_miles": 2810.5, "drive_time_hours": 50.31, "fuel_stops": 6,
    "gallons_used": 281.05, "gallons_purchased": 231.0,
    "total_fuel_cost": 705.51, "average_price_paid": 3.054
  },
  "fuel_stops": [
    { "stop": 1, "opis_id": 72445, "name": "SHEETZ #639", "address": "I-80 Exit 223",
      "city": "Youngstown", "state": "OH", "location": { "lat": 41.09909, "lng": -80.6459 },
      "mile_marker": 396.1, "miles_off_route": 3.8,
      "price_per_gallon": 3.059, "fuel_on_arrival_miles": 104.0, "gallons": 35.7, "cost": 109.21 },
    "... 5 more"
  ],
  "route": { "type": "Feature", "geometry": { "type": "LineString", "coordinates": [[-73.94, 40.66], "..."] } },
  "assumptions": { "vehicle_range_miles": 500, "miles_per_gallon": 10, "starts_with_full_tank": true,
                   "station_corridor_miles": 10, "stop_penalty_usd": 5.0, "note": "..." },
  "meta": { "stations_on_route": 459, "routing_api_calls": 1, "geocoding_api_calls": 0,
            "cached": false, "compute_ms": 1929 }
}
```

The map comes back in two forms:
- `route` is a GeoJSON LineString for any map library.
- `map_url` opens an interactive Leaflet map with the route and every stop (screenshot above). It reuses the cached plan, so opening it costs no extra API call.

| Status | When |
|---|---|
| 400 | Missing or invalid input, or a location outside the USA |
| 422 | No road route (e.g. Hawaii), or a stretch with no station within 500 miles |
| 502 | The routing service is down |

## How it works

1. **Geocoding, usually with no API call.**
   - `City, ST` is looked up in a gazetteer built from the US Census Gazetteer (`data/us_places.csv`, 47k places).
   - `lat,lng` is parsed directly.
   - Only free-form addresses go to Nominatim (OpenStreetMap), and those results are cached.
2. **One routing call.** OSRM (`router.project-osrm.org`) is free and needs no key. It returns the full route geometry, distance and duration. Routes are cached.
3. **Finding stations on the route, in about 40 ms.** At load time, each truck stop in the price file is geocoded to its town:
   - Census first, then a committed Nominatim cache for the ~170 unincorporated towns the Census lacks.
   - That covers all 6,626 US stations. The 620 Canadian rows are skipped.
   - A station listed several times keeps its lowest price.

   Per request, the route is resampled every 0.5 miles into a scipy KD-tree. A station counts as "on the route" if its town is within 10 miles, and it gets the mile marker of its nearest route point.
4. **Choosing stops, in about 50–100 ms** (`routing/services/optimizer.py`). This is an exact dynamic programme over (station, fuel in tank), with fuel in whole miles from 0 to 500:
   - At each station the vehicle either drives past or buys fuel.
   - The cheapest way to buy up to each fuel level is a running prefix minimum, so each station is one O(500) numpy step.
   - The objective is **fuel cost + `stop_penalty` × stops**.

   **Why the stop penalty.** The pure cheapest plan (`stop_penalty=0`) for New York to Los Angeles has 18 stops, several buying under 2 gallons to save a few cents. The default of $5 per stop gives 6 stops for $7.04 more, +1%. Five stops is the minimum possible for 2,810 miles. The penalty only steers the choice of stops; it is never added to `total_fuel_cost`.

### Assumptions
- The vehicle leaves with a **full tank**, which is the standard formulation. `total_fuel_cost` is the money spent at the listed stops, and the vehicle buys only what it needs to reach the finish. So a trip under 500 miles needs no stop and costs $0.
- Station coordinates are town centres, because the CSV has highway-exit addresses rather than coordinates. That's why there's a 10-mile corridor.
- Range, mpg, corridor width and the default stop penalty are set in `FUEL_PLANNER` in `config/settings.py`.

## Project layout

```
routing/services/
  geocoding.py   start/finish -> coordinates (offline first)
  osrm.py        the single routing API call (cached)
  stations.py    station arrays held in memory, loaded once per process
  planner.py     route -> stations on route -> optimiser -> response
  optimizer.py   the dynamic programme (pure, no Django, unit-tested vs brute force)
routing/management/commands/
  load_fuel_stations.py   CSV -> DB (+ --nominatim for towns the Census lacks)
  build_us_places.py      regenerates data/us_places.csv from the Census Gazetteer
```
