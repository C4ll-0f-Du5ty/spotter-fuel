"""Input validation for the fuel-plan endpoint."""

from __future__ import annotations

from rest_framework import serializers

from .services.geocode import parse_location
from .services.stations import get_city_gazetteer

# Generous US bounding box (includes Alaska and Hawaii).
US_LAT_RANGE = (18.0, 71.5)
US_LNG_RANGE = (-179.5, -66.0)


class FuelPlanRequestSerializer(serializers.Serializer):
    start = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Start location as 'City, ST' (e.g. 'Denver, CO').",
    )
    finish = serializers.CharField(
        required=False,
        allow_blank=True,
        help_text="Finish location as 'City, ST' (e.g. 'Kansas City, MO').",
    )
    start_lat = serializers.FloatField(
        required=False, help_text="Start latitude (alternative to `start`)."
    )
    start_lng = serializers.FloatField(required=False, help_text="Start longitude.")
    finish_lat = serializers.FloatField(required=False, help_text="Finish latitude.")
    finish_lng = serializers.FloatField(required=False, help_text="Finish longitude.")
    corridor_miles = serializers.FloatField(
        required=False,
        min_value=0.1,
        max_value=50.0,
        help_text="How far off the route a station may be (default 5 miles).",
    )
    initial_fuel_miles = serializers.FloatField(
        required=False,
        min_value=0.0,
        max_value=1000.0,
        help_text="Fuel in the tank at the start in miles of range (default 500 = full tank).",
    )
    min_purchase_gallons = serializers.FloatField(
        required=False,
        min_value=0.0,
        max_value=50.0,
        help_text="Minimum fuel purchase per stop in gallons (default 5; 0 = pure cost optimum).",
    )
    refresh = serializers.BooleanField(
        required=False,
        default=False,
        help_text="Bypass the route cache and call the routing provider again.",
    )

    def _resolve_coordinates(self, attrs: dict, prefix: str) -> tuple[float, float, str | None]:
        lat_key, lng_key = f"{prefix}_lat", f"{prefix}_lng"
        has_lat, has_lng = lat_key in attrs, lng_key in attrs
        name = (attrs.get(prefix) or "").strip()

        if has_lat != has_lng:
            raise serializers.ValidationError(f"Provide both {lat_key} and {lng_key}, or neither.")
        if has_lat and has_lng:
            lat, lng = float(attrs[lat_key]), float(attrs[lng_key])
            return lat, lng, None
        if not name:
            raise serializers.ValidationError(
                f"Provide either `{prefix}` ('City, ST') or `{lat_key}` and `{lng_key}`."
            )
        try:
            city, state = parse_location(name)
        except ValueError as exc:
            raise serializers.ValidationError({prefix: str(exc)}) from exc
        match = get_city_gazetteer().resolve(city, state)
        if match is None:
            raise serializers.ValidationError(
                {prefix: f"Could not find a US location named {name!r}. Try 'City, ST'."}
            )
        return match.lat, match.lng, f"{match.name}, {match.state}"

    def validate(self, attrs: dict) -> dict:
        lat1, lng1, label1 = self._resolve_coordinates(attrs, "start")
        lat2, lng2, label2 = self._resolve_coordinates(attrs, "finish")

        for label, lat, lng in (("start", lat1, lng1), ("finish", lat2, lng2)):
            if not (US_LAT_RANGE[0] <= lat <= US_LAT_RANGE[1]) or not (
                US_LNG_RANGE[0] <= lng <= US_LNG_RANGE[1]
            ):
                raise serializers.ValidationError(
                    {label: "Coordinates must be within the United States."}
                )

        if abs(lat1 - lat2) < 1e-6 and abs(lng1 - lng2) < 1e-6:
            raise serializers.ValidationError("Start and finish must be different locations.")

        return {
            "origin_label": label1,
            "origin_lat": lat1,
            "origin_lng": lng1,
            "destination_label": label2,
            "destination_lat": lat2,
            "destination_lng": lng2,
            "corridor_miles": attrs.get("corridor_miles"),
            "initial_fuel_miles": attrs.get("initial_fuel_miles"),
            "min_purchase_gallons": attrs.get("min_purchase_gallons"),
            "refresh": bool(attrs.get("refresh", False)),
        }
