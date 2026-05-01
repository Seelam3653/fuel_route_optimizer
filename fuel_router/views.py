"""
REST API views for the Spotter fuel route optimizer.
"""
import logging
import math
from django.shortcuts import render
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.permissions import AllowAny

from fuel_router.models import FuelStation
from fuel_router.services.geocoder import geocode_location
from fuel_router.services.routing import get_route
from fuel_router.services.optimizer import find_optimal_stops

logger = logging.getLogger(__name__)


class RouteView(APIView):
    """
    POST /api/route/

    Body:
        {
            "start": "New York, NY",
            "end": "Los Angeles, CA"
        }

    Returns the optimal fuel stops, total cost, and route GeoJSON.
    """
    authentication_classes = []  # Disable CSRF for this API
    permission_classes = [AllowAny]

    def post(self, request):
        start_str = request.data.get("start", "").strip()
        end_str = request.data.get("end", "").strip()

        if not start_str or not end_str:
            return Response(
                {"error": "Both 'start' and 'end' fields are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ── Step 1: Geocode start and end ────────────────────────────────────
        start_coords = geocode_location(start_str)
        if not start_coords:
            return Response(
                {"error": f"Could not geocode start location: '{start_str}'"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        end_coords = geocode_location(end_str)
        if not end_coords:
            return Response(
                {"error": f"Could not geocode end location: '{end_str}'"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        start_lat, start_lon = start_coords
        end_lat, end_lon = end_coords

        # ── Step 2: Get route from ORS (single API call) ─────────────────────
        try:
            route_data = get_route(start_lat, start_lon, end_lat, end_lon)
        except RuntimeError as e:
            return Response({"error": str(e)}, status=status.HTTP_502_BAD_GATEWAY)

        coordinates = route_data["coordinates"]  # [[lon, lat], ...]
        total_miles = route_data["distance_miles"]

        # ── Step 3: Query fuel stations in bounding box ───────────────────────
        lats = [c[1] for c in coordinates]
        lons = [c[0] for c in coordinates]
        margin = 0.7  # ~40 miles buffer in degrees

        lat_min = min(lats) - margin
        lat_max = max(lats) + margin
        lon_min = min(lons) - margin
        lon_max = max(lons) + margin

        stations_qs = FuelStation.objects.filter(
            latitude__gte=lat_min,
            latitude__lte=lat_max,
            longitude__gte=lon_min,
            longitude__lte=lon_max,
            latitude__isnull=False,
            longitude__isnull=False,
        )

        total_station_count = FuelStation.objects.count()
        if total_station_count == 0:
            return Response(
                {"error": "No fuel stations in database. Run: python manage.py load_fuel_data"},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # ── Step 4: Run optimizer ─────────────────────────────────────────────
        stops, total_cost = find_optimal_stops(coordinates, total_miles, stations_qs)

        # ── Step 5: Build response ────────────────────────────────────────────
        response_data = {
            "start": start_str,
            "end": end_str,
            "start_coords": {"lat": start_lat, "lon": start_lon},
            "end_coords": {"lat": end_lat, "lon": end_lon},
            "total_distance_miles": round(total_miles, 2),
            "total_duration_hours": round(route_data["duration_seconds"] / 3600, 2),
            "total_fuel_cost_usd": total_cost,
            "num_fuel_stops": len(stops),
            "fuel_stops": [
                {
                    "stop_number": i + 1,
                    "name": s.name,
                    "address": s.address,
                    "city": s.city,
                    "state": s.state,
                    "retail_price_per_gallon": s.retail_price,
                    "gallons_purchased": s.gallons_purchased,
                    "cost_usd": s.cost,
                    "latitude": s.latitude,
                    "longitude": s.longitude,
                    "distance_from_start_miles": s.distance_from_start_miles,
                }
                for i, s in enumerate(stops)
            ],
            "route": route_data["geojson"],
        }

        return Response(response_data, status=status.HTTP_200_OK)


class MapView(APIView):
    """
    GET /map/ — Interactive Leaflet map page.
    Optionally accepts query params ?start=...&end=... to pre-fill the form.
    """

    def get(self, request):
        context = {
            "start": request.GET.get("start", ""),
            "end": request.GET.get("end", ""),
        }
        return render(request, "fuel_router/map.html", context)
