# Spotter · Fuel Route Planner API

A production-quality **Django + Django REST Framework** API that plans the
cheapest possible fuel stops for a road trip inside the USA.

> **Input:** a start and a finish (US city + state, or raw coordinates).
> **Output:** the driving route, the cost-optimal fuel stops, and the total money
> spent on fuel for a vehicle with a **500-mile range** running at **10 mpg**.

The interesting part is what it *doesn't* do: it never calls a map service per
station. It fetches the route **once**, then matches all ~6,600 truck stops to
that geometry **locally** with NumPy/SciPy, and solves the purchase plan with an
**exact dynamic program** that is cross-checked against a brute-force solver in
the test suite.

---

## Highlights

- **One routing call per unique trip.** Route geometry is cached, and station
  matching is fully offline. Repeated queries make **zero** upstream calls
  (`meta.route_api_calls == 0`).
- **No geocoding API.** An offline GeoNames-derived gazetteer resolves
  `City, ST` in-process, so the request path has no third-party geocoder.
- **Exact optimizer.** The DP finds the true minimum-cost plan (not a greedy
  heuristic) and supports a realistic minimum purchase per stop.
- **Fast.** Cross-country (Los Angeles → New York City, ~2,794 mi, 34k route points) is solved in
  roughly **170 ms of local compute**; regional routes are a few milliseconds.
- **Battle-tested.** 64 tests, including a property-based cross-check of the
  optimizer against an independent `O(N·C²)` solver, plus Ruff lint/format in CI.
- **Complete deliverable.** Interactive Leaflet demo, Swagger docs, Postman
  collection, Dockerfile, docker-compose (API + Redis), and a GitHub Actions
  workflow.

---

## Quick start (no API key required)

```bash
git clone https://github.com/C4ll-0f-Du5ty/spotter-fuel.git
cd spotter-fuel

python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
# source .venv/bin/activate

pip install -r requirements.txt
python manage.py runserver
```

Then open:

| URL | What it is |
| --- | --- |
| <http://127.0.0.1:8000/demo/> | Interactive map demo |
| <http://127.0.0.1:8000/api/docs/> | Swagger UI |
| <http://127.0.0.1:8000/api/v1/fuel-plan/?start=Denver,%20CO&finish=Kansas%20City,%20MO> | The API |

The default routing provider is the public **OSRM demo server**, which needs no
key. For production use, set `ROUTING_PROVIDER=openrouteservice` and
`ORS_API_KEY=...` (a provider abstraction is built in), or self-host OSRM.

---

## API

### `GET|POST /api/v1/fuel-plan/`

**Query / body parameters**

| Name | Type | Default | Description |
| --- | --- | --- | --- |
| `start` | string | — | Start as `"City, ST"` (e.g. `Denver, CO`). |
| `finish` | string | — | Finish as `"City, ST"`. |
| `start_lat` / `start_lng` | float | — | Coordinates instead of `start` (must provide both). |
| `finish_lat` / `finish_lng` | float | — | Coordinates instead of `finish`. |
| `corridor_miles` | float | `5` | How far off the route a station may be. |
| `initial_fuel_miles` | float | `500` | Fuel in the tank at the start, in miles of range. |
| `min_purchase_gallons` | float | `5` | Minimum purchase per stop (`0` = pure cost optimum). |
| `refresh` | bool | `false` | Bypass the route cache and call the provider again. |

Provide either `start`/`finish` **or** the matching `*_lat`/`*_lng` pair for each
endpoint.

**Example**

```bash
curl "http://127.0.0.1:8000/api/v1/fuel-plan/?start=Denver,%20CO&finish=Kansas%20City,%20MO"
```

```bash
curl -X POST http://127.0.0.1:8000/api/v1/fuel-plan/ \
  -H "Content-Type: application/json" \
  -d '{"start_lat":39.7392,"start_lng":-104.9903,"finish_lat":39.0997,"finish_lng":-94.5786}'
```

**Trimmed response**

```jsonc
{
  "origin":      { "label": "Denver, CO", "lat": 39.7392, "lng": -104.9903 },
  "destination": { "label": "Kansas City, MO", "lat": 39.0997, "lng": -94.5786 },
  "route": {
    "distance_miles": 604.0,
    "duration_minutes": 548,
    "geometry": { "type": "LineString", "coordinates": [[-104.99, 39.74], "…"] },
    "geometry_points": 2500
  },
  "vehicle": { "max_range_miles": 500.0, "mpg": 10.0, "tank_gallons": 50.0, "initial_fuel_miles": 500.0 },
  "fuel_stops": [
    {
      "sequence": 1,
      "name": "PWI #574",
      "address": "I-70, EXIT 193",
      "city": "Bunker Hill", "state": "KS",
      "lat": 39.0899, "lng": -98.7037,
      "price_per_gallon": 2.959,
      "distance_from_start_miles": 371.9,
      "detour_from_route_miles": 0.0,
      "gallons": 10.4,
      "cost_usd": 30.77
    }
  ],
  "summary": {
    "num_stops": 1,
    "gallons_consumed": 60.4,
    "gallons_purchased": 10.4,
    "total_fuel_cost_usd": 30.77,
    "average_price_paid_per_gallon": 2.959,
    "route_average_price_per_gallon": 3.2612,
    "cost_at_route_average_price_usd": 33.92,
    "savings_vs_route_average_usd": 3.15,
    "final_fuel_remaining_miles": 0.0
  },
  "assumptions": {
    "start_with_full_tank": true,
    "corridor_miles": 5.0,
    "min_purchase_gallons": 5.0,
    "fuel_stops_chosen_by": "minimum total fuel cost (exact dynamic program)",
    "prices_source": "OPIS fuel-prices-for-be-assessment.csv"
  },
  "meta": {
    "routing_provider": "osrm",
    "route_api_calls": 1,
    "cache_hit": false,
    "candidate_stations": 28,
    "stations_in_index": 6626,
    "upstream_ms": 891.3,
    "local_compute_ms": 302.2,
    "compute_ms": 1193.5
  }
}
```

### Other endpoints

| Endpoint | Description |
| --- | --- |
| `GET /` | Service index with links. |
| `GET /health/` | Liveness + index size and active provider. |
| `GET /api/schema/` | OpenAPI 3 schema. |
| `GET /api/docs/` | Swagger UI. |
| `GET /demo/` | Leaflet demo map. |

**Error contract**

| Status | When |
| --- | --- |
| `400` | Invalid input (bad location, missing field, outside the US…). |
| `422` | No station within range — includes `gap_start_miles`, `gap_end_miles`, `gap_miles`, `max_range_miles`. |
| `502` | The upstream routing provider failed. |

---

## How it works

```text
                     ┌─────────────────────────── one network call ───────────────────────────┐
 start/finish ──► geocode (offline gazetteer) ──► routing provider (OSRM / ORS) ──► route cache
                                                                                          │
                                                                                          ▼
        response ◄── payload builder ◄── exact DP optimizer ◄── station projection (NumPy/SciPy)
```

1. **Geocode locally.** `City, ST` is resolved against a bundled gazetteer built
   from GeoNames — no per-request geocoder.
2. **Route once.** The provider abstraction returns full-resolution geometry;
   results are cached (`ROUTE_CACHE_TTL`). The public OSRM demo server is the
   key-less default.
3. **Match stations in-process.** ~6,600 US truck stops are projected onto the
   route polyline with a `cKDTree` + vectorised segment projection. A bounding
   box prefilter and a 0.25-mile de-duplication keep the candidate set small
   (the cheapest station in a town wins).
4. **Optimise exactly.** A dynamic program over `(station, fuel level)` minimises
   fuel cost subject to the 500-mile range. Fuel levels are discretised to one
   mile of range, which is far finer than the price data.
5. **Build the response.** Route geometry is decimated for the payload (the DP
   still uses full resolution), and `meta` reports provider calls, cache status,
   and detailed timing.

### Why not greedy?

The classic “drive to the next cheaper station or fill up” rule is a good
heuristic but **not always optimal**. The test-suite demonstrates random cases
where it loses, and verifies the DP against an independent brute-force solver on
hundreds of instances (worst absolute difference `0.000000`).

### Why `min_purchase_gallons = 5`?

Without a floor, the pure optimum contains unrealistic micro-stops (buying
0.4 gallons). A 5-gallon minimum removes them for a few cents: on Los Angeles → New York City the
pure optimum is **$699.80 / 15 stops**, while the 5-gallon policy is
**$700.02 / 13 stops**. Pass `min_purchase_gallons=0` to get the pure optimum.

### Assumptions

- The vehicle starts with a **full tank**; only en-route purchases are costed.
- Stations are assumed reachable if the straight-line detour from the route is
  within `corridor_miles` (default 5). For tighter budgets you can lower it.
- Prices come straight from the supplied `fuel-prices-for-be-assessment.csv`.

---

## Data pipeline

The source CSV has **no coordinates**, so the repo ships two derived, committed
artefacts:

| File | Contents |
| --- | --- |
| `data/us_cities.csv` | Offline gazetteer (21,739 places) built from GeoNames `US.txt`. |
| `data/stations.json` | 6,626 US stations with coordinates, deduplicated by OPIS ID. |

Rebuild them (developers only):

```bash
# 1. Download https://download.geonames.org/export/dump/US.zip and extract US.txt
python scripts/build_gazetteer.py --geonames /path/to/US.txt

# 2. Enrich the OPIS CSV using the gazetteer
python manage.py enrich_stations
```

Coverage: **100%** of the 3,813 US city/state pairs in the CSV are resolved
(exact match, spacing variants, fuzzy fallback within state, and a handful of
manual overrides). 905 duplicate station IDs are collapsed to the cheapest
observation; 620 non-US rows (Canadian provinces) are skipped.

---

## Performance

Measured on a laptop against the live OSRM demo server:

| Route | Distance | Candidates | Local compute | Upstream | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Denver → Kansas City | 604 mi | 28 | **~5 ms** | ~890 ms | ~1.2 s |
| Los Angeles → New York City | 2,794 mi | 176 | **~171 ms** | ~1.0 s | ~1.2 s |

The upstream routing call dominates the first request. Repeat requests are
served entirely from cache, and all station matching / optimisation stays local.

---

## Configuration

Copy `.env.example` to `.env` (all values have defaults):

| Variable | Default | Description |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | dev key | Set a real secret in production. |
| `DJANGO_DEBUG` | `true` | Disable in production. |
| `DJANGO_ALLOWED_HOSTS` | `*` | Comma-separated hosts. |
| `ROUTING_PROVIDER` | `osrm` | `osrm` or `openrouteservice`. |
| `ORS_API_KEY` | — | Required for OpenRouteService. |
| `VEHICLE_MAX_RANGE_MILES` | `500` | Vehicle range. |
| `VEHICLE_MPG` | `10` | Fuel economy. |
| `STATION_CORRIDOR_MILES` | `5` | Default detour corridor. |
| `MIN_PURCHASE_GALLONS` | `5` | Default minimum purchase. |
| `ROUTE_CACHE_TTL` | `86400` | Route cache lifetime (seconds). |
| `REDIS_URL` | — | Use Redis instead of local memory cache. |
| `THROTTLE_ANON` | `120/min` | Anonymous rate limit. |

---

## Testing & quality

```bash
pip install -r requirements-dev.txt
pytest            # 64 tests
ruff check .      # lint
ruff format --check .
```

The suite covers the geometry engine, station projection, the optimizer
(including the brute-force cross-check and infeasibility), geocoding, both
routing providers (via `respx`, no network), the enrichment command, and the
HTTP API (validation, caching, `route_api_calls`, 422/502 behaviour). CI runs
lint, format check, and tests on every push.

---

## Docker

```bash
docker compose up --build     # API on :8000 + Redis
# or just the API
docker build -t spotter-fuel .
docker run -p 8000:8000 spotter-fuel
```

The image runs Gunicorn as an unprivileged user with a health check.

---

## Project layout

```text
config/                 Django settings, URLs, WSGI/ASGI
fuel/
  services/
    geocode.py          Offline gazetteer + "City, ST" parsing
    geo.py              Haversine + vectorised point-to-polyline projection
    stations.py         In-memory station index and corridor candidates
    routing.py          OSRM/ORS provider abstraction + route cache
    optimizer.py        Exact DP refuelling solver
    planner.py          Orchestrates the full response
  management/commands/enrich_stations.py
  templates/demo.html   Leaflet demo
  serializers.py        Input validation
  views.py              API + health + demo views
data/                   Committed derived datasets
scripts/build_gazetteer.py
tests/                  Pytest suite
postman/                Postman collection
```

---

## Attribution & licenses

- Truck-stop prices: supplied assessment CSV (OPIS-derived).
- Place coordinates: [GeoNames](https://www.geonames.org/) (CC BY 4.0).
- Routing: [OSRM](https://project-osrm.org/) demo server / OpenRouteService.
- Map tiles in the demo: Esri Dark Gray Canvas, with an OpenStreetMap fallback.

The public OSRM demo server is intended for light/demo use. For production
traffic, self-host OSRM or use OpenRouteService with your own key.

Code released under the MIT License.
