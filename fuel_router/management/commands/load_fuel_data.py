"""
Management command: load_fuel_data

Reads the fuel prices CSV, geocodes each unique city/state combination,
and stores all stations in the FuelStation database table.

Usage:
    python manage.py load_fuel_data
    python manage.py load_fuel_data --csv path/to/fuel-prices.csv
    python manage.py load_fuel_data --force   # re-import even if data exists
"""
import csv
import time
import os
import logging
from django.core.management.base import BaseCommand, CommandError
from django.conf import settings
from fuel_router.models import FuelStation
from fuel_router.services.geocoder import geocode_city_state

logger = logging.getLogger(__name__)

DEFAULT_CSV = os.path.join(settings.BASE_DIR, "fuel-prices-for-be-assessment.csv")

# US state codes only (filter out Canadian provinces)
US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
    "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
    "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
    "DC",
}


class Command(BaseCommand):
    help = "Load fuel station data from CSV into the database (geocodes city/state)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--csv",
            default=DEFAULT_CSV,
            help=f"Path to the fuel prices CSV file (default: {DEFAULT_CSV})",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Re-import data even if the table already has records.",
        )

    def handle(self, *args, **options):
        csv_path = options["csv"]
        force = options["force"]

        if not os.path.exists(csv_path):
            raise CommandError(f"CSV file not found: {csv_path}")

        # Skip if already loaded
        if not force and FuelStation.objects.exists():
            count = FuelStation.objects.count()
            self.stdout.write(
                self.style.WARNING(
                    f"Database already has {count} stations. Use --force to re-import."
                )
            )
            return

        if force:
            self.stdout.write("--force: clearing existing data...")
            FuelStation.objects.all().delete()

        self.stdout.write(f"Reading CSV: {csv_path}")

        # Step 1: Read all rows, group unique city/state pairs
        rows = []
        city_state_pairs: set[tuple[str, str]] = set()

        with open(csv_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                state = row["State"].strip()
                if state not in US_STATES:
                    continue  # Skip Canadian stations
                rows.append(row)
                city_state_pairs.add((row["City"].strip(), state))

        self.stdout.write(
            f"Found {len(rows)} US stations across {len(city_state_pairs)} unique city/state pairs."
        )

        # Step 2: Geocode each unique city/state (rate limited to 1 req/sec)
        self.stdout.write("Geocoding city/state combinations (this may take a few minutes)...")
        coords_map: dict[tuple[str, str], tuple[float, float] | None] = {}
        total = len(city_state_pairs)

        for i, (city, state) in enumerate(sorted(city_state_pairs)):
            result = geocode_city_state(city, state)
            coords_map[(city, state)] = result
            if (i + 1) % 50 == 0:
                self.stdout.write(f"  Geocoded {i + 1}/{total} city/state pairs...")

        geocoded_count = sum(1 for v in coords_map.values() if v is not None)
        self.stdout.write(
            f"Geocoding complete: {geocoded_count}/{total} pairs resolved."
        )

        # Step 3: Bulk-create FuelStation records
        self.stdout.write("Inserting stations into database...")
        stations = []
        skipped = 0

        for row in rows:
            city = row["City"].strip()
            state = row["State"].strip()
            coords = coords_map.get((city, state))

            try:
                price = float(row["Retail Price"])
            except (ValueError, KeyError):
                skipped += 1
                continue

            lat, lon = (coords[0], coords[1]) if coords else (None, None)

            stations.append(
                FuelStation(
                    opis_id=int(row["OPIS Truckstop ID"]) if row["OPIS Truckstop ID"].strip().isdigit() else 0,
                    name=row["Truckstop Name"].strip(),
                    address=row["Address"].strip(),
                    city=city,
                    state=state,
                    rack_id=row.get("Rack ID", "").strip(),
                    retail_price=price,
                    latitude=lat,
                    longitude=lon,
                )
            )

        # Use bulk_create with batch_size for efficiency
        FuelStation.objects.bulk_create(stations, batch_size=500)

        with_coords = sum(1 for s in stations if s.latitude is not None)
        self.stdout.write(
            self.style.SUCCESS(
                f"\n✅ Loaded {len(stations)} stations "
                f"({with_coords} with coordinates, {skipped} skipped)."
            )
        )
