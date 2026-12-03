"""Build data/us_boundary.json from the US Census cartographic boundary file (public domain).

Only needed when regenerating the committed file:
    python manage.py build_us_boundary

Output: a list of rings, each a list of [lon, lat] points (50 states, DC and territories).
"""

import io
import json
import struct
import zipfile
from pathlib import Path

import requests
from django.conf import settings
from django.core.management.base import BaseCommand

URL = "https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_nation_5m.zip"


def read_rings(shp: bytes) -> list[list[list[float]]]:
    """Every ring of every polygon in an ESRI shapefile (.shp)."""
    rings, pos = [], 100  # the file header is 100 bytes
    while pos < len(shp):
        length = struct.unpack(">i", shp[pos + 4 : pos + 8])[0] * 2
        record = shp[pos + 8 : pos + 8 + length]
        pos += 8 + length
        num_parts, num_points = struct.unpack("<ii", record[36:44])
        starts = [*struct.unpack(f"<{num_parts}i", record[44 : 44 + 4 * num_parts]), num_points]
        points = list(struct.iter_unpack("<dd", record[44 + 4 * num_parts : 44 + 4 * num_parts + 16 * num_points]))
        rings += [[[round(x, 4), round(y, 4)] for x, y in points[a:b]] for a, b in zip(starts, starts[1:])]
    return rings


class Command(BaseCommand):
    help = "Download the Census outline of the USA and write data/us_boundary.json"

    def handle(self, *args, **options):
        resp = requests.get(URL, timeout=120)
        resp.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            rings = read_rings(zf.read(next(n for n in zf.namelist() if n.endswith(".shp"))))
        out = Path(settings.DATA_DIR) / "us_boundary.json"
        out.write_text(json.dumps(rings, separators=(",", ":")) + "\n")
        self.stdout.write(self.style.SUCCESS(f"Wrote {len(rings)} rings to {out}"))
