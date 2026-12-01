"""Offline US town gazetteer (built from the US Census Gazetteer, see build_us_places)."""

import csv
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from django.conf import settings

from .text import name_key


@dataclass(frozen=True)
class Place:
    name: str
    state: str
    lat: float
    lon: float


@lru_cache(maxsize=1)
def _index() -> dict[tuple[str, str], Place]:
    path = Path(settings.DATA_DIR) / "us_places.csv"
    with path.open(newline="") as fh:
        return {
            (row["state"], row["key"]): Place(row["name"], row["state"], float(row["lat"]), float(row["lon"]))
            for row in csv.DictReader(fh)
        }


def lookup(city: str, state: str) -> Place | None:
    return _index().get((state.upper(), name_key(city)))
