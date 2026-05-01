# Spotter – Route Fuel Optimizer API

A Django-based REST API that calculates the optimal driving route between two USA locations and identifies the most cost-effective fuel stops along the way.

## Features

- **Route Optimization:** Computes the best route using OpenRouteService (ORS).
- **Fuel Stop Selection:** Uses a greedy algorithm to find the cheapest fuel stations within a 500-mile tank range.
- **Interactive Map:** Visualizes the route and fuel stops using Leaflet.js.
- **Geocoded Data:** Includes a pre-geocoded database of over 8,000 fuel stations across the USA.

## Prerequisites

- Python 3.10+
- [OpenRouteService API Key](https://openrouteservice.org/dev/#/signup) (Free tier)

## Installation

1. **Clone the repository:**
   ```bash
   git clone <your-repository-url>
   cd spotter
   ```

2. **Create a virtual environment:**
   ```bash
   python -m venv venv
   # Windows:
   venv\Scripts\activate
   # macOS/Linux:
   source venv/bin/activate
   ```

3. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

## Setup

1. **Environment Variables:**
   Copy the example environment file and add your API key:
   ```bash
   cp .env.example .env
   ```
   Edit `.env` and set your `ORS_API_KEY`.

2. **Run Migrations:**
   ```bash
   python manage.py migrate
   ```

3. **Load Fuel Data:**
   Populate the database with fuel station data (includes one-time geocoding):
   ```bash
   python manage.py load_fuel_data
   ```

## Running the Application

Start the development server:
```bash
python manage.py runserver
```

### Accessing the Project:
- **Interactive Map:** [http://127.0.0.1:8000/map/](http://127.0.0.1:8000/map/)
- **API Endpoint:** [http://127.0.0.1:8000/api/route/](http://127.0.0.1:8000/api/route/)

## API Usage

**Endpoint:** `POST /api/route/`

**Request Body:**
```json
{
  "start": "New York, NY",
  "end": "Los Angeles, CA"
}
```

**Response:**
Returns a JSON object containing `total_distance_miles`, `total_fuel_cost_usd`, a list of `fuel_stops`, and the full GeoJSON `route`.

## Testing

Run the automated test suite:
```bash
python manage.py test fuel_router
```
