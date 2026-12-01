"""Build data/us_places.csv from the US Census Gazetteer (public domain).

Only needed when regenerating the committed file:
    python manage.py build_us_places

Output columns: state, key, name, lat, lon. Incorporated places and CDPs take priority over
county subdivisions (townships), which fill the gaps for truck stops in unincorporated areas.
"""

import csv
import io
import re
import zipfile
from pathlib import Path

import requests
from django.conf import settings
from django.core.management.base import BaseCommand

from routing.services.text import US_STATES, name_key

BASE = "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2023_Gazetteer/"
SOURCES = [("2023_Gaz_place_national.zip", 0), ("2023_Gaz_cousubs_national.zip", 1)]

_BALANCE = re.compile(r"\s*\(balance\)$", re.I)
_LSAD = re.compile(
    r"\s+(city and borough|consolidated government|metropolitan government|metro government|"
    r"unified government|urban county|charter township|city|town|village|cdp|borough|"
    r"municipality|township|ccd|plantation|ut|district|precinct|gore|grant|location|purchase)$",
    re.I,
)


def clean_name(raw: str) -> str:
    return _LSAD.sub("", _BALANCE.sub("", raw.strip())).strip()


class Command(BaseCommand):
    help = "Download the Census gazetteer and write data/us_places.csv"

    def handle(self, *args, **options):
        best: dict[tuple[str, str], tuple] = {}  # (state, key) -> (priority, -land_area, name, lat, lon)
        aliases: dict[tuple[str, str], tuple] = {}
        for filename, priority in SOURCES:
            self.stdout.write(f"Downloading {filename} ...")
            blob = requests.get(BASE + filename, timeout=120).content
            with zipfile.ZipFile(io.BytesIO(blob)) as zf:
                text = zf.read(zf.namelist()[0]).decode("latin-1")
            rows = csv.reader(io.StringIO(text), delimiter="\t")
            header = [h.strip() for h in next(rows)]
            col = {h: i for i, h in enumerate(header)}
            for row in rows:
                state = row[col["USPS"]].strip()
                if state not in US_STATES:
                    continue
                name = clean_name(row[col["NAME"]])
                if not name or name.lower().startswith("unorganized"):
                    continue
                record = (
                    priority,
                    -int(row[col["ALAND"]]),
                    name,
                    float(row[col["INTPTLAT"]]),
                    float(row[col["INTPTLONG"]].strip()),
                )
                key = (state, name_key(name))
                if key not in best or record < best[key]:
                    best[key] = record
                # Short forms: "Nashville-Davidson" -> "Nashville", "Boise City" -> "Boise".
                for short in {re.split(r"[-/]", name)[0].strip(), re.sub(r"\s+City$", "", name)}:
                    if short and short != name:
                        alias = (state, name_key(short))
                        if alias not in aliases or record < aliases[alias]:
                            aliases[alias] = record

        for key, record in aliases.items():
            best.setdefault(key, record)

        out = Path(settings.DATA_DIR) / "us_places.csv"
        with out.open("w", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(["state", "key", "name", "lat", "lon"])
            for (state, key), (_, _, name, lat, lon) in sorted(best.items()):
                writer.writerow([state, key, name, f"{lat:.6f}", f"{lon:.6f}"])
        self.stdout.write(self.style.SUCCESS(f"Wrote {len(best):,} places to {out}"))
