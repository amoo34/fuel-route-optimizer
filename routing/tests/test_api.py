from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase

from routing.models import FuelStation
from routing.services.geocoding import geocode
from routing.services.stations import clear_station_cache


def fake_osrm(*args, **kwargs):
    """A straight north-south route along lon -97 from lat 30 to lat 45 (~1,036 miles)."""
    response = mock.Mock()
    coords = [[-97.0, 30.0 + i * 0.5] for i in range(31)]
    response.json.return_value = {
        "code": "Ok",
        "routes": [{"distance": 1_036 * 1609.344, "duration": 16 * 3600, "geometry": {"coordinates": coords}}],
    }
    return response


class TripPlanApiTests(TestCase):
    def setUp(self):
        cache.clear()
        clear_station_cache()
        for opis_id, lat, price in [(1, 34.0, "3.50"), (2, 36.5, "2.90"), (3, 40.0, "3.20"), (4, 43.0, "3.99")]:
            FuelStation.objects.create(
                opis_id=opis_id, name=f"Stop {opis_id}", address="I-35", city="X", state="TX",
                rack_id=1, price=Decimal(price), latitude=lat, longitude=-97.0, geocode_source="census",
            )

    def tearDown(self):
        clear_station_cache()

    @mock.patch("routing.services.osrm.requests.get", side_effect=fake_osrm)
    def test_plan_makes_one_routing_call_and_returns_stops(self, osrm):
        resp = self.client.get("/api/route/", {"start": "30,-97", "finish": "45,-97"})
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(osrm.call_count, 1)
        self.assertEqual(body["meta"]["routing_api_calls"], 1)
        self.assertGreaterEqual(body["summary"]["fuel_stops"], 1)
        self.assertAlmostEqual(body["summary"]["total_fuel_cost"], sum(s["cost"] for s in body["fuel_stops"]), places=1)
        self.assertEqual(body["route"]["geometry"]["type"], "LineString")
        self.assertIn("/api/route/map/", body["map_url"])
        # The cheapest station (2.90) is the one we should fill up at.
        self.assertEqual(body["fuel_stops"][0]["opis_id"], 2)

        # Same request again (and the map page): served from cache, no new routing call.
        self.client.post("/api/route/", {"start": "30,-97", "finish": "45,-97"}, content_type="application/json")
        self.assertEqual(self.client.get(body["map_url"]).status_code, 200)
        self.assertEqual(osrm.call_count, 1)

    def test_map_page_lets_browser_send_referer_to_tile_server(self):
        # OpenStreetMap blocks tile requests without a Referer; Django's default "same-origin" strips it.
        resp = self.client.get("/api/route/map/")
        self.assertEqual(resp.headers["Referrer-Policy"], "strict-origin-when-cross-origin")

    def test_rejects_locations_outside_usa(self):
        resp = self.client.get("/api/route/", {"start": "51.5,-0.12", "finish": "45,-97"})
        self.assertEqual(resp.status_code, 400)

    def test_requires_both_locations(self):
        self.assertEqual(self.client.get("/api/route/", {"start": "Dallas, TX"}).status_code, 400)


class GeocodingTests(TestCase):
    def test_city_state_resolves_offline(self):
        with mock.patch("routing.services.geocoding.requests.get") as http:
            loc = geocode("Saint Louis, Missouri")
            self.assertFalse(http.called)
        self.assertEqual(loc.source, "census")
        self.assertAlmostEqual(loc.lat, 38.6, delta=0.2)
