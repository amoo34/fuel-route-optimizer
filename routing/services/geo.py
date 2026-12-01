"""Small vectorised geometry helpers (numpy)."""

import numpy as np

EARTH_RADIUS_MILES = 3958.8


def haversine_miles(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))


def to_unit_vectors(lat, lon) -> np.ndarray:
    """Lat/lon in degrees -> 3D points on the unit sphere, so Euclidean KD-trees work globally."""
    lat, lon = np.radians(lat), np.radians(lon)
    return np.column_stack((np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)))


def miles_to_chord(miles: float) -> float:
    """Great-circle distance in miles -> straight-line distance between unit vectors."""
    return 2 * np.sin(miles / (2 * EARTH_RADIUS_MILES))


def chord_to_miles(chord):
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.clip(chord / 2, 0, 1))


def resample_polyline(lat, lon, step_miles: float):
    """Points every `step_miles` along a polyline, plus each point's distance from the start.

    Routing APIs drop vertices on long straight stretches; resampling makes sure a station next
    to such a stretch is still close to *some* sampled point.
    """
    lat, lon = np.asarray(lat, dtype=float), np.asarray(lon, dtype=float)
    seg = haversine_miles(lat[:-1], lon[:-1], lat[1:], lon[1:])
    cumulative = np.concatenate(([0.0], np.cumsum(seg)))
    total = cumulative[-1]
    samples = np.arange(0.0, total, step_miles)
    samples = np.append(samples, total)
    return np.interp(samples, cumulative, lat), np.interp(samples, cumulative, lon), samples
