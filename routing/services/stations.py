"""In-memory index of geocoded fuel stations, loaded from the database once per process."""

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from routing.models import FuelStation

from .geo import to_unit_vectors


@dataclass(frozen=True)
class StationIndex:
    ids: np.ndarray  # OPIS ids
    names: list[str]
    addresses: list[str]
    cities: list[str]
    states: list[str]
    prices: np.ndarray  # USD per gallon
    lat: np.ndarray
    lon: np.ndarray
    xyz: np.ndarray  # unit vectors, for KD-tree queries against the route

    def __len__(self):
        return len(self.ids)


@lru_cache(maxsize=1)
def get_station_index() -> StationIndex:
    rows = list(
        FuelStation.objects.filter(latitude__isnull=False).values_list(
            "opis_id", "name", "address", "city", "state", "price", "latitude", "longitude"
        )
    )
    if not rows:
        empty = np.empty(0)
        return StationIndex(empty, [], [], [], [], empty, empty, empty, np.empty((0, 3)))
    ids, names, addresses, cities, states, prices, lat, lon = zip(*rows)
    lat_arr, lon_arr = np.array(lat), np.array(lon)
    return StationIndex(
        ids=np.array(ids),
        names=list(names),
        addresses=list(addresses),
        cities=list(cities),
        states=list(states),
        prices=np.array([float(p) for p in prices]),
        lat=lat_arr,
        lon=lon_arr,
        xyz=to_unit_vectors(lat_arr, lon_arr),
    )


def clear_station_cache():
    get_station_index.cache_clear()
