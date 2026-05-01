"""
OpenRouteService (ORS) routing wrapper.
Performs a single API call to get the full driving route between two points.
"""
import logging
import requests
from django.conf import settings

logger = logging.getLogger(__name__)

ORS_BASE_URL = "https://api.openrouteservice.org/v2/directions/driving-car"

METERS_TO_MILES = 0.000621371

# Simple in-memory cache for routes to avoid redundant API calls
_route_cache = {}


def get_route(
    start_lat: float,
    start_lon: float,
    end_lat: float,
    end_lon: float,
) -> dict:
    """
    Call ORS once with start and end coordinates.

    Returns a dict:
    {
        "distance_miles": float,
        "duration_seconds": float,
        "coordinates": [[lon, lat], ...],   # Full route polyline (lon, lat order for GeoJSON)
        "geojson": {...}                     # Raw GeoJSON FeatureCollection
    }

    Raises RuntimeError on API failure.
    """
    cache_key = (round(start_lat, 4), round(start_lon, 4), round(end_lat, 4), round(end_lon, 4))
    if cache_key in _route_cache:
        logger.info(f"Returning cached route for {cache_key}")
        return _route_cache[cache_key]
    if not settings.ORS_API_KEY:
        raise RuntimeError(
            "ORS_API_KEY is not set. Please add it to your .env file. "
            "Get a free key at https://openrouteservice.org/dev/#/signup"
        )

    api_key = settings.ORS_API_KEY.strip()

    # We switch to the GET method as it has shown to be more reliable for directions
    # in this environment and successfully bypasses the 403 Forbidden error.
    params = {
        "api_key": api_key,
        "start": f"{start_lon},{start_lat}",
        "end": f"{end_lon},{end_lat}",
    }

    logger.info(f"Calling ORS GET API: ({start_lat},{start_lon}) → ({end_lat},{end_lon})")

    try:
        response = requests.get(
            ORS_BASE_URL,
            params=params,
            timeout=30,
        )
        response.raise_for_status()
    except requests.exceptions.HTTPError as e:
        error_body = response.text
        try:
            error_json = response.json()
            if "error" in error_json:
                error_body = error_json["error"]
        except Exception:
            pass
        logger.error(f"ORS API error {response.status_code}: {error_body}")
        raise RuntimeError(f"ORS API error {response.status_code}: {error_body}") from e
    except requests.exceptions.RequestException as e:
        logger.error(f"ORS API request failed: {e}")
        raise RuntimeError(f"ORS API request failed: {e}") from e


    data = response.json()

    try:
        feature = data["features"][0]
        properties = feature["properties"]
        summary = properties["summary"]
        coordinates = feature["geometry"]["coordinates"]  # [[lon, lat], ...]

        distance_meters = summary["distance"]
        duration_seconds = summary["duration"]
        distance_miles = distance_meters * METERS_TO_MILES

        logger.info(f"ORS route: {distance_miles:.1f} miles, {duration_seconds/3600:.1f} hours")

        result = {
            "distance_miles": distance_miles,
            "duration_seconds": duration_seconds,
            "coordinates": coordinates,  # [[lon, lat], ...]
            "geojson": data,
        }
        _route_cache[cache_key] = result
        return result

    except (KeyError, IndexError) as e:
        raise RuntimeError(f"Unexpected ORS response format: {e}. Response: {data}") from e
