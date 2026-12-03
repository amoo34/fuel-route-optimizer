"""Is a point inside the USA? Offline check against the Census outline (see build_us_boundary)."""

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
from django.conf import settings

# The outline is slightly simplified and stops at the shoreline, so piers and waterfronts can fall
# just outside it. Points this close still count as inside.
TOLERANCE_MILES = 0.5
MILES_PER_DEGREE = 69.09


@lru_cache(maxsize=1)
def _segments() -> tuple[np.ndarray, np.ndarray]:
    """Start and end points ([lon, lat]) of every edge of the outline."""
    rings = [np.array(ring) for ring in json.loads((Path(settings.DATA_DIR) / "us_boundary.json").read_text())]
    return np.vstack([r[:-1] for r in rings]), np.vstack([r[1:] for r in rings])


def in_usa(lat: float, lon: float) -> bool:
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return False
    a, b = _segments()
    # Even-odd rule: a ray going east from an inside point crosses the outline an odd number of times.
    crosses = (a[:, 1] > lat) != (b[:, 1] > lat)
    p, q = a[crosses], b[crosses]
    crossing_lon = p[:, 0] + (q[:, 0] - p[:, 0]) * (lat - p[:, 1]) / (q[:, 1] - p[:, 1])
    if np.count_nonzero(lon < crossing_lon) % 2:
        return True
    return _miles_to_outline(lat, lon, a, b) <= TOLERANCE_MILES


def _miles_to_outline(lat: float, lon: float, a: np.ndarray, b: np.ndarray) -> float:
    """Distance to the nearest edge, on a flat projection centred on the point."""
    scale = np.array([MILES_PER_DEGREE * np.cos(np.radians(lat)), MILES_PER_DEGREE])
    start, edge = (a - [lon, lat]) * scale, (b - a) * scale
    length_sq = np.maximum((edge**2).sum(axis=1), 1e-12)
    t = np.clip(-(start * edge).sum(axis=1) / length_sq, 0, 1)
    return float(np.sqrt(((start + t[:, None] * edge) ** 2).sum(axis=1)).min())
