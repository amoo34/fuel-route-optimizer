"""Place-name normalisation shared by the gazetteer builder, the station loader and the geocoder.

The fuel CSV and the US Census gazetteer spell the same town differently
("Saint Johns" vs "St. Johns", "Mc Calla" vs "McCalla"), so every name is reduced to a
lowercase alphanumeric key before it is compared.
"""

import re
import unicodedata

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
STATE_BY_NAME = {name.lower(): code for code, name in US_STATES.items()}

_ABBREVIATIONS = [
    (re.compile(r"\bste\.?\s"), "sainte "),
    (re.compile(r"\bst\.?\s"), "saint "),
    (re.compile(r"\bmt\.?\s"), "mount "),
    (re.compile(r"\bft\.?\s"), "fort "),
]
_NON_ALNUM = re.compile(r"[^a-z0-9]")


def name_key(name: str) -> str:
    """Return a comparison key: 'St. Johns' -> 'saintjohns', 'Mc Calla' -> 'mccalla'."""
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    text = " " + ascii_name.strip().lower() + " "
    for pattern, replacement in _ABBREVIATIONS:
        text = pattern.sub(replacement, text)
    return _NON_ALNUM.sub("", text)


def state_code(value: str) -> str | None:
    """Accept 'TX', 'tx' or 'Texas' and return 'TX'; None if it is not a US state."""
    value = value.strip()
    if value.upper() in US_STATES:
        return value.upper()
    return STATE_BY_NAME.get(value.lower())
