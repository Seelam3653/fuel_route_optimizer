"""
Geocoding service using Nominatim (OpenStreetMap).
Handles both city geocoding and station address geocoding.
"""
import time
import logging
from geopy.geocoders import Nominatim
from geopy.exc import GeocoderTimedOut, GeocoderUnavailable

logger = logging.getLogger(__name__)

_geocoder = Nominatim(user_agent="spotter_fuel_router/1.0")

# In-memory cache for city-level geocoding
_city_cache: dict[str, tuple[float, float] | None] = {}


def geocode_location(location_str: str) -> tuple[float, float] | None:
    """
    Geocode a free-text location (e.g. 'New York, NY' or a full address).
    Returns (latitude, longitude) or None if not found.
    """
    if location_str in _city_cache:
        return _city_cache[location_str]

    for attempt in range(3):
        try:
            result = _geocoder.geocode(
                f"{location_str}, USA",
                exactly_one=True,
                timeout=10,
                country_codes="us",
            )
            if result:
                coords = (result.latitude, result.longitude)
                _city_cache[location_str] = coords
                return coords
            # Try without country restriction
            result = _geocoder.geocode(location_str, exactly_one=True, timeout=10)
            if result:
                coords = (result.latitude, result.longitude)
                _city_cache[location_str] = coords
                return coords
            _city_cache[location_str] = None
            return None
        except (GeocoderTimedOut, GeocoderUnavailable) as e:
            logger.warning(f"Geocoding attempt {attempt + 1} failed for '{location_str}': {e}")
            time.sleep(1)
    _city_cache[location_str] = None
    return None


def geocode_city_state(city: str, state: str) -> tuple[float, float] | None:
    """
    Geocode by city + state (USA). Used during CSV import.
    Rate-limited to respect Nominatim's 1 req/sec policy.
    """
    key = f"{city},{state}"
    if key in _city_cache:
        return _city_cache[key]

    for attempt in range(3):
        try:
            result = _geocoder.geocode(
                f"{city}, {state}, USA",
                exactly_one=True,
                timeout=10,
            )
            time.sleep(1.1)  # Nominatim rate limit: max 1 req/sec
            if result:
                coords = (result.latitude, result.longitude)
                _city_cache[key] = coords
                return coords
            _city_cache[key] = None
            return None
        except (GeocoderTimedOut, GeocoderUnavailable) as e:
            logger.warning(f"Geocoding attempt {attempt + 1} failed for '{city}, {state}': {e}")
            time.sleep(2)

    _city_cache[key] = None
    return None
