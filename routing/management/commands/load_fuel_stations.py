"""Load the OPIS fuel price CSV into the database, geocoding each station to its town.

    python manage.py load_fuel_stations                     # uses data/fuel-prices.csv
    python manage.py load_fuel_stations --csv other.csv

Geocoding is done once, here, so the API never geocodes stations at request time:
  1. Offline lookup of "City, ST" in data/us_places.csv (US Census Gazetteer).
  2. data/station_geocodes.json, a committed cache of the few towns the gazetteer lacks
     (filled once with --nominatim, which calls OpenStreetMap Nominatim at 1 request/second).
Non-US rows (Canadian provinces) are skipped, since routes are USA-only.
"""

import csv
import json
import time
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import requests
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from routing.models import FuelStation
from routing.services import places
from routing.services.stations import clear_station_cache
from routing.services.text import US_STATES, name_key


class Command(BaseCommand):
    help = "Import fuel stations and prices from the OPIS CSV"

    def add_arguments(self, parser):
        parser.add_argument("--csv", default=str(Path(settings.DATA_DIR) / "fuel-prices.csv"))
        parser.add_argument(
            "--nominatim",
            action="store_true",
            help="Geocode towns missing from the gazetteer via Nominatim and save them to the cache file.",
        )

    def handle(self, *args, **options):
        rows_by_id: dict[int, list[dict]] = defaultdict(list)
        skipped_non_us = 0
        with open(options["csv"], newline="", encoding="utf-8-sig") as fh:
            for row in csv.DictReader(fh):
                row = {k.strip(): (v or "").strip() for k, v in row.items()}
                if row["State"] not in US_STATES:
                    skipped_non_us += 1
                    continue
                rows_by_id[int(row["OPIS Truckstop ID"])].append(row)

        cache_path = Path(settings.DATA_DIR) / "station_geocodes.json"
        cache: dict[str, list[float] | None] = json.loads(cache_path.read_text()) if cache_path.exists() else {}

        stations, missing = [], set()
        for opis_id, rows in rows_by_id.items():
            cheapest = min(rows, key=lambda r: Decimal(r["Retail Price"]))
            city, state = cheapest["City"], cheapest["State"]
            lat = lon = None
            source = ""
            place = places.lookup(city, state)
            cache_key = f"{state}|{name_key(city)}"
            if place:
                lat, lon, source = place.lat, place.lon, "census"
            elif cache.get(cache_key):
                lat, lon = cache[cache_key]
                source = "nominatim"
            else:
                missing.add((city, state))
            stations.append(
                FuelStation(
                    opis_id=opis_id,
                    name=cheapest["Truckstop Name"],
                    address=cheapest["Address"],
                    city=city,
                    state=state,
                    rack_id=int(cheapest["Rack ID"]),
                    price=Decimal(cheapest["Retail Price"]),
                    latitude=lat,
                    longitude=lon,
                    geocode_source=source,
                )
            )

        if missing and options["nominatim"]:
            self._geocode_missing(missing, cache, cache_path)
            for station in stations:
                coords = cache.get(f"{station.state}|{name_key(station.city)}")
                if station.latitude is None and coords:
                    station.latitude, station.longitude = coords
                    station.geocode_source = "nominatim"

        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations, batch_size=1000)
        clear_station_cache()

        located = sum(1 for s in stations if s.latitude is not None)
        self.stdout.write(
            self.style.SUCCESS(
                f"Loaded {len(stations):,} US stations ({located:,} geocoded, "
                f"{len(stations) - located} without coordinates); skipped {skipped_non_us} non-US rows."
            )
        )
        unresolved = sorted({(s.city, s.state) for s in stations if s.latitude is None})
        if unresolved:
            self.stdout.write(f"Towns not geocoded: {unresolved[:30]}{' ...' if len(unresolved) > 30 else ''}")
            if not options["nominatim"]:
                self.stdout.write("Re-run with --nominatim to geocode them.")

    def _geocode_missing(self, missing, cache, cache_path):
        cfg = settings.FUEL_PLANNER
        session = requests.Session()
        session.headers["User-Agent"] = cfg["USER_AGENT"]
        for city, state in sorted(missing):
            key = f"{state}|{name_key(city)}"
            if key in cache:
                continue
            resp = session.get(
                f"{cfg['NOMINATIM_URL']}/search",
                params={"city": city, "state": state, "country": "USA", "format": "json", "limit": 1},
                timeout=cfg["HTTP_TIMEOUT_SECONDS"],
            )
            results = resp.json() if resp.ok else []
            cache[key] = [float(results[0]["lat"]), float(results[0]["lon"])] if results else None
            self.stdout.write(f"  {city}, {state}: {cache[key]}")
            time.sleep(1.1)  # Nominatim usage policy: max 1 request per second.
        cache_path.write_text(json.dumps(cache, indent=1, sort_keys=True))
