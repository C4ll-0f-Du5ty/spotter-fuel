"""HTTP layer for the fuel-planning API."""

from __future__ import annotations

import logging

from django.conf import settings
from django.views.generic import TemplateView
from drf_spectacular.utils import OpenApiExample, OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import FuelPlanRequestSerializer
from .services.optimizer import InfeasibleRouteError
from .services.planner import Location, build_fuel_plan
from .services.routing import RoutingError, get_provider
from .services.stations import get_station_index

logger = logging.getLogger(__name__)


def _error(code: str, message: str, **extra) -> dict:
    payload = {"error": {"code": code, "message": message}}
    payload["error"].update(extra)
    return payload


class RootView(APIView):
    @extend_schema(exclude=True)
    def get(self, request: Request) -> Response:
        return Response(
            {
                "service": "Spotter Fuel Plan API",
                "docs": request.build_absolute_uri("/api/docs/"),
                "schema": request.build_absolute_uri("/api/schema/"),
                "demo_map": request.build_absolute_uri("/demo/"),
                "fuel_plan": request.build_absolute_uri("/api/v1/fuel-plan/"),
                "health": request.build_absolute_uri("/health/"),
            }
        )


class HealthView(APIView):
    @extend_schema(exclude=True)
    def get(self, request: Request) -> Response:
        index = get_station_index()
        return Response(
            {
                "status": "ok",
                "stations_indexed": len(index),
                "routing_provider": get_provider().name,
                "max_range_miles": settings.FUEL["MAX_RANGE_MILES"],
                "mpg": settings.FUEL["MPG"],
            }
        )


class DemoView(TemplateView):
    template_name = "demo.html"


_SAMPLE_RESPONSE = {
    "origin": {"label": "Denver, CO", "lat": 39.7392, "lng": -104.9903},
    "destination": {"label": "Kansas City, MO", "lat": 39.0997, "lng": -94.5786},
    "route": {
        "distance_miles": 604.3,
        "duration_minutes": 548,
        "geometry": {"type": "LineString", "coordinates": [[-104.99, 39.74], "…"]},
    },
    "vehicle": {
        "max_range_miles": 500,
        "mpg": 10,
        "tank_gallons": 50.0,
        "initial_fuel_miles": 500,
    },
    "fuel_stops": [
        {
            "sequence": 1,
            "name": "PILOT TRAVEL CENTER #1243",
            "city": "Gila Bend",
            "state": "AZ",
            "price_per_gallon": 3.899,
            "distance_from_start_miles": 412.7,
            "detour_from_route_miles": 0.0,
            "gallons": 9.1,
            "cost_usd": 35.48,
        }
    ],
    "summary": {
        "num_stops": 1,
        "gallons_consumed": 60.4,
        "gallons_purchased": 10.4,
        "total_fuel_cost_usd": 35.48,
        "average_price_paid_per_gallon": 3.899,
        "route_average_price_per_gallon": 3.612,
        "savings_vs_route_average_usd": 2.13,
    },
    "meta": {
        "routing_provider": "osrm",
        "route_api_calls": 1,
        "cache_hit": False,
        "candidate_stations": 812,
        "stations_in_index": 6718,
        "compute_ms": 287.4,
    },
}


class FuelPlanView(APIView):
    @extend_schema(
        tags=["fuel-plan"],
        summary="Plan a cost-optimal fuel route",
        description=(
            "Accepts either 'City, ST' strings (`start`/`finish`) or explicit "
            "coordinates. Returns the route geometry, optimal fuel stops for a "
            "500-mile / 10-mpg vehicle, and the total fuel cost.\n\n"
            "The routing provider is called at most once per unique trip; repeat "
            "requests are served from cache (`meta.route_api_calls` is 0)."
        ),
        parameters=[FuelPlanRequestSerializer],
        responses={
            200: OpenApiResponse(
                response=None,
                description="Fuel plan",
                examples=[OpenApiExample("Example", value=_SAMPLE_RESPONSE)],
            ),
            400: OpenApiResponse(description="Invalid input"),
            422: OpenApiResponse(description="Route is not reachable with a 500-mile range"),
            502: OpenApiResponse(description="Routing provider unavailable"),
        },
    )
    def get(self, request: Request) -> Response:
        return self._handle(request.query_params)

    @extend_schema(
        tags=["fuel-plan"],
        summary="Plan a cost-optimal fuel route (POST)",
        request=FuelPlanRequestSerializer,
        responses={
            200: OpenApiResponse(
                response=None,
                description="Fuel plan",
                examples=[OpenApiExample("Example", value=_SAMPLE_RESPONSE)],
            ),
        },
    )
    def post(self, request: Request) -> Response:
        return self._handle(request.data)

    def _handle(self, data) -> Response:
        serializer = FuelPlanRequestSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        params = serializer.validated_data

        origin = Location(
            label=params["origin_label"],
            lat=params["origin_lat"],
            lng=params["origin_lng"],
        )
        destination = Location(
            label=params["destination_label"],
            lat=params["destination_lat"],
            lng=params["destination_lng"],
        )

        try:
            payload = build_fuel_plan(
                origin,
                destination,
                corridor_miles=params["corridor_miles"],
                initial_fuel_miles=params["initial_fuel_miles"],
                min_purchase_gallons=params["min_purchase_gallons"],
                refresh=params["refresh"],
            )
        except InfeasibleRouteError as exc:
            logger.info("Infeasible route: %s", exc)
            return Response(
                _error(
                    "infeasible_route",
                    str(exc),
                    gap_start_miles=round(exc.gap_start_miles, 1),
                    gap_end_miles=round(exc.gap_end_miles, 1),
                    gap_miles=round(exc.gap_miles, 1),
                    max_range_miles=exc.capacity_miles,
                ),
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except RoutingError as exc:
            logger.warning("Routing provider error: %s", exc)
            return Response(
                _error("routing_provider_error", str(exc)),
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response(payload)
