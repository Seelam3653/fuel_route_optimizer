"""
Greedy fuel-stop optimizer.

Given:
  - A driving route as a list of [lon, lat] coordinates (from ORS)
  - All fuel stations in the DB with lat/lon
  - Vehicle max range: 500 miles
  - Fuel efficiency: 10 MPG → 50-gallon tank equivalent

Algorithm:
  1. Project all stations onto the route (find closest route point)
  2. Start at origin with a full tank (500 miles range remaining)
  3. From current position, look ahead up to 500 miles along route
  4. Among all stations in that window, pick the CHEAPEST one
  5. Refuel there: calculate gallons purchased to fill tank, compute cost
  6. Repeat until destination reached
  7. Return list of selected stops + total cost
"""
import math
import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

# Vehicle constants
MAX_RANGE_MILES = 500.0
EFFICIENCY_MPG = 10.0
TANK_GALLONS = MAX_RANGE_MILES / EFFICIENCY_MPG  # 50 gallons

# Corridor width: stations must be within this many miles of the route
CORRIDOR_MILES = 40.0

EARTH_RADIUS_MILES = 3958.8

# Cost per mile for detour penalty (fuel + wear & tear)
# Helps avoid 40-mile detours just to save 1 cent per gallon.
COST_PER_MILE = 0.60 
AVERAGE_REFUEL_GALLONS = 40.0


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Haversine distance in miles between two lat/lon points."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(a))


def cumulative_distances(coordinates: list[list[float]]) -> list[float]:
    """
    Given ORS coordinates [[lon, lat], ...], return cumulative mile markers
    for each point along the route.
    """
    distances = [0.0]
    for i in range(1, len(coordinates)):
        lon1, lat1 = coordinates[i - 1]
        lon2, lat2 = coordinates[i]
        d = haversine(lat1, lon1, lat2, lon2)
        distances.append(distances[-1] + d)
    return distances


def project_station_onto_route(
    station_lat: float,
    station_lon: float,
    coordinates: list[list[float]],
    cum_distances: list[float],
) -> tuple[float, float]:
    """
    Find the closest point on the route to a station using a two-pass search.
    This is O(sqrt(N)) instead of O(N), which is critical for long routes.
    """
    n = len(coordinates)
    if n == 0:
        return 0.0, float("inf")

    # ── Pass 1: Coarse search (every ~10th point) ───────────────────────────
    step = max(1, n // 100)  # Check at most 100 points initially
    min_perp_sq = float("inf")
    best_idx = 0

    for i in range(0, n, step):
        lon, lat = coordinates[i]
        # Quick squared distance check in degrees (approximation for pass 1)
        d_sq = (lat - station_lat)**2 + (lon - station_lon)**2
        if d_sq < min_perp_sq:
            min_perp_sq = d_sq
            best_idx = i

    # ── Pass 2: Local refinement ───────────────────────────────────────────
    # Search around the best coarse point found
    search_start = max(0, best_idx - step)
    search_end = min(n, best_idx + step + 1)
    
    min_perp = float("inf")
    best_route_dist = cum_distances[best_idx]

    for i in range(search_start, search_end):
        lon, lat = coordinates[i]
        perp = haversine(station_lat, station_lon, lat, lon)
        if perp < min_perp:
            min_perp = perp
            best_route_dist = cum_distances[i]

    return best_route_dist, min_perp


@dataclass
class FuelStop:
    station_id: int
    name: str
    address: str
    city: str
    state: str
    retail_price: float
    latitude: float
    longitude: float
    distance_from_start_miles: float
    gallons_purchased: float
    cost: float


def find_optimal_stops(
    route_coordinates: list[list[float]],
    total_route_miles: float,
    stations_qs,  # Django QuerySet of FuelStation objects
) -> tuple[list[FuelStop], float]:
    """
    Main optimizer entry point.

    Args:
        route_coordinates: [[lon, lat], ...] from ORS
        total_route_miles: total route distance
        stations_qs: QuerySet of FuelStation (pre-filtered by bounding box)

    Returns:
        (list of FuelStop, total_fuel_cost_usd)
    """
    # Compute cumulative mile markers for each route point
    cum_distances = cumulative_distances(route_coordinates)
    total_miles = cum_distances[-1]

    logger.info(f"Optimizer: total route = {total_miles:.1f} miles, "
                f"{stations_qs.count()} stations in bounding box")

    # Get route bounding box to quickly skip far-away stations
    lats = [c[1] for c in route_coordinates]
    lons = [c[0] for c in route_coordinates]
    # Corridor margin in degrees (~1 deg = 69 miles)
    margin_deg = (CORRIDOR_MILES + 10) / 60.0 
    lat_min, lat_max = min(lats) - margin_deg, max(lats) + margin_deg
    lon_min, lon_max = min(lons) - margin_deg, max(lons) + margin_deg

    # Project all stations onto the route: filter by corridor width
    projected = []
    for station in stations_qs:
        if station.latitude is None or station.longitude is None:
            continue
        
        # Fast bounding box check (square distance check in degrees)
        if not (lat_min <= station.latitude <= lat_max and 
                lon_min <= station.longitude <= lon_max):
            continue

        route_dist, perp_dist = project_station_onto_route(
            station.latitude, station.longitude,
            route_coordinates, cum_distances
        )
        if perp_dist <= CORRIDOR_MILES:
            projected.append({
                "station": station,
                "route_dist": route_dist,
                "perp_dist": perp_dist,
            })

    # Sort stations by position along route
    projected.sort(key=lambda x: x["route_dist"])

    logger.info(f"Optimizer: {len(projected)} stations within {CORRIDOR_MILES}-mile corridor")

    # Greedy algorithm
    stops: list[FuelStop] = []
    total_cost = 0.0
    current_position_miles = 0.0  # miles along route
    current_range_miles = MAX_RANGE_MILES  # start with full tank

    while current_position_miles < total_miles:
        remaining = total_miles - current_position_miles

        # If we can reach the destination, we're done
        if current_range_miles >= remaining:
            logger.info(f"Can reach destination from mile {current_position_miles:.1f} "
                        f"with {current_range_miles:.1f} miles remaining")
            break

        # Define the look-ahead window: [current, current + max_range]
        window_end = current_position_miles + current_range_miles

        # Find all stations in the look-ahead window
        # Must be ahead of current position AND reachable
        candidates = [
            p for p in projected
            if current_position_miles < p["route_dist"] <= window_end
        ]

        if not candidates:
            # No station in range — this shouldn't happen with good data,
            # but handle gracefully by taking the next closest station
            ahead = [p for p in projected if p["route_dist"] > current_position_miles]
            if not ahead:
                logger.warning("No more stations ahead — route may be unreachable")
                break
            candidates = [ahead[0]]
            logger.warning(f"No station in range at mile {current_position_miles:.1f}, "
                           f"forcing stop at mile {candidates[0]['route_dist']:.1f}")

        # Pick the station with the best "effective price" (retail price + detour penalty)
        def get_effective_price(p):
            # 2 * perp_dist because you have to drive to the station and back to the route
            detour_cost = (2 * p["perp_dist"] * COST_PER_MILE) / AVERAGE_REFUEL_GALLONS
            return p["station"].retail_price + detour_cost

        best = min(candidates, key=get_effective_price)
        station = best["station"]
        station_route_dist = best["route_dist"]
        
        # Log if we picked a more expensive retail price because it was closer
        cheapest_retail = min(candidates, key=lambda x: x["station"].retail_price)
        if station.id != cheapest_retail["station"].id:
            logger.info(f"  Accuracy: Picked {station.name} (${station.retail_price:.2f}) over "
                        f"{cheapest_retail['station'].name} (${cheapest_retail['station'].retail_price:.2f}) "
                        f"due to {best['perp_dist']:.1f}mi vs {cheapest_retail['perp_dist']:.1f}mi detour.")

        # Calculate miles driven to this stop
        miles_driven = station_route_dist - current_position_miles
        gallons_used = miles_driven / EFFICIENCY_MPG

        # Fill the tank completely at this stop
        gallons_to_fill = TANK_GALLONS - (current_range_miles / EFFICIENCY_MPG - gallons_used)
        # Simpler: after driving to station, remaining range = current_range - miles_driven
        range_at_station = current_range_miles - miles_driven
        gallons_to_fill = TANK_GALLONS - (range_at_station / EFFICIENCY_MPG)
        gallons_to_fill = max(0.0, gallons_to_fill)
        cost = gallons_to_fill * station.retail_price

        total_cost += cost

        stop = FuelStop(
            station_id=station.id,
            name=station.name,
            address=station.address,
            city=station.city,
            state=station.state,
            retail_price=station.retail_price,
            latitude=station.latitude,
            longitude=station.longitude,
            distance_from_start_miles=round(station_route_dist, 2),
            gallons_purchased=round(gallons_to_fill, 2),
            cost=round(cost, 2),
        )
        stops.append(stop)

        logger.info(f"  Stop {len(stops)}: {station.name}, {station.city}, {station.state} "
                    f"@ mile {station_route_dist:.1f}, ${station.retail_price:.3f}/gal, "
                    f"{gallons_to_fill:.1f} gal, cost ${cost:.2f}")

        # Move to this station with a full tank
        current_position_miles = station_route_dist
        current_range_miles = MAX_RANGE_MILES  # refueled to full

    return stops, round(total_cost, 2)
