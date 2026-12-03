"""Django settings for the fuel route optimizer."""

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-insecure-key-change-me")
DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
ALLOWED_HOSTS = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "routing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# Routes are cached so repeat requests (and the /map/ view) never hit the routing API again.
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "TIMEOUT": 60 * 60 * 24,
        "OPTIONS": {"MAX_ENTRIES": 1000},
    }
}

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ],
    "UNAUTHENTICATED_USER": None,
}

# The map page loads OpenStreetMap tiles, which are refused ("403 Access blocked") without a Referer.
# Django's default policy, "same-origin", strips it; this one sends only our origin cross-site.
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Fuel planning ---------------------------------------------------------------------------
FUEL_PLANNER = {
    "VEHICLE_RANGE_MILES": 500,
    "MILES_PER_GALLON": 10,
    # Stations are geocoded to their town centre, and interstate exits sit a few miles out of
    # town, so a station counts as "on the route" if its town is within this many miles of it.
    "CORRIDOR_MILES": 10,
    # Each extra stop is "charged" this many dollars when choosing stops (not added to the fuel
    # bill). Without it the cheapest plan adds tiny top-ups to save cents: NY->LA goes from 18
    # stops to 6 for +1% fuel cost. Clients can override per request (0 = pure cheapest fuel).
    "STOP_PENALTY_USD": 5.0,
    # Free routing API (OSRM public demo server, no key needed). Swap for a self-hosted OSRM.
    "OSRM_URL": os.environ.get("OSRM_URL", "https://router.project-osrm.org"),
    # Fallback geocoder for inputs that aren't "City, ST" or "lat,lng" (e.g. street addresses).
    "NOMINATIM_URL": os.environ.get("NOMINATIM_URL", "https://nominatim.openstreetmap.org"),
    "HTTP_TIMEOUT_SECONDS": 20,
    "USER_AGENT": "fuel-route-optimizer/1.0 (Django assessment project)",
}
