"""Django settings for the Spotter fuel-planning API."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    raw = os.getenv(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-only-insecure-secret-key-change-me")
DEBUG = env_bool("DJANGO_DEBUG", True)
ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "*") or ["*"]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "fuel",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": []},
    }
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
    }
}

# The API is stateless; this cache stores route geometry to avoid duplicate
# upstream routing calls.  Swap for Redis in production via the env vars below.
if os.getenv("REDIS_URL"):
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": os.environ["REDIS_URL"],
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "spotter-fuel",
        }
    }

STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ],
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # The API is public and stateless, so no authentication is required.
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": os.getenv("THROTTLE_ANON", "120/min"),
    },
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Spotter Fuel Plan API",
    "DESCRIPTION": (
        "Given a start and finish inside the USA, returns the driving route, "
        "the cost-optimal fuel stops (500 mile range, 10 mpg) and the total "
        "fuel cost. Uses one routing call per unique trip."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

# ---------------------------------------------------------------------------
# Domain configuration
# ---------------------------------------------------------------------------
FUEL = {
    "STATIONS_PATH": BASE_DIR / "data" / "stations.json",
    "CITIES_PATH": BASE_DIR / "data" / "us_cities.csv",
    "ROUTING_PROVIDER": os.getenv("ROUTING_PROVIDER", "osrm"),
    "OSRM_BASE_URL": os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org"),
    "ORS_BASE_URL": os.getenv("ORS_BASE_URL", "https://api.openrouteservice.org"),
    "ORS_API_KEY": os.getenv("ORS_API_KEY", ""),
    "HTTP_TIMEOUT": float(os.getenv("HTTP_TIMEOUT", "20")),
    "MAX_RANGE_MILES": float(os.getenv("VEHICLE_MAX_RANGE_MILES", "500")),
    "MPG": float(os.getenv("VEHICLE_MPG", "10")),
    "CORRIDOR_MILES": float(os.getenv("STATION_CORRIDOR_MILES", "5")),
    "MIN_PURCHASE_GALLONS": float(os.getenv("MIN_PURCHASE_GALLONS", "5")),
    "ROUTE_CACHE_TTL": int(os.getenv("ROUTE_CACHE_TTL", "86400")),
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "simple": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "simple"},
    },
    "root": {"handlers": ["console"], "level": os.getenv("LOG_LEVEL", "INFO")},
}
