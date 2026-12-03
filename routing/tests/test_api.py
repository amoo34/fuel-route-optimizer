from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase

from routing.models import FuelStation
from routing.services.geocoding import GeocodingError, geocode, in_usa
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

    @mock.patch("routing.services.osrm.requests.get", side_effect=fake_osrm)
    def test_rejects_coordinates_just_across_the_border(self, osrm):
        for start in ("43.6532,-79.3832", "32.5149,-117.0382"):  # Toronto, Tijuana
            resp = self.client.get("/api/route/", {"start": start, "finish": "45,-97"})
            self.assertEqual(resp.status_code, 400, start)
        self.assertFalse(osrm.called)

    @mock.patch("routing.services.osrm.requests.get", side_effect=fake_osrm)
    def test_works_without_trailing_slash(self, osrm):
        data = {"start": "30,-97", "finish": "45,-97"}
        self.assertEqual(self.client.post("/api/route", data, content_type="application/json").status_code, 200)
        self.assertEqual(self.client.get("/api/route", data).status_code, 200)
        self.assertEqual(self.client.get("/api/route/map", data).status_code, 200)

    @mock.patch("routing.services.osrm.requests.get", side_effect=fake_osrm)
    def test_total_trip_cost_also_prices_the_starting_tank(self, osrm):
        FuelStation.objects.create(
            opis_id=5, name="Near start", address="I-35", city="X", state="TX",
            rack_id=1, price=Decimal("3.00"), latitude=30.1, longitude=-97.0, geocode_source="census",
        )
        body = self.client.get("/api/route/", {"start": "30,-97", "finish": "45,-97"}).json()
        summary, tank = body["summary"], body["starting_fuel"]
        self.assertAlmostEqual(tank["gallons"] + summary["gallons_purchased"], summary["gallons_used"], places=1)
        self.assertEqual(tank["price_per_gallon"], 3.0)
        self.assertEqual(tank["priced_at"]["opis_id"], 5)
        self.assertAlmostEqual(tank["cost"], tank["gallons"] * 3.0, places=2)
        self.assertAlmostEqual(summary["total_trip_fuel_cost"], summary["total_fuel_cost"] + tank["cost"], places=2)

    @mock.patch("routing.services.osrm.requests.get")
    def test_short_trip_has_no_stops_but_a_real_trip_cost(self, osrm):
        osrm.return_value.json.return_value = {
            "code": "Ok",
            "routes": [{"distance": 300 * 1609.344, "duration": 5 * 3600,
                        "geometry": {"coordinates": [[-97.0, 33.0], [-97.0, 37.342]]}}],
        }
        body = self.client.get("/api/route/", {"start": "33,-97", "finish": "37.342,-97"}).json()
        self.assertEqual(body["summary"]["fuel_stops"], 0)
        self.assertEqual(body["summary"]["total_fuel_cost"], 0)
        # 30 gallons. No station in the first 25 miles, so the first one on the route (3.50) sets the price.
        self.assertAlmostEqual(body["summary"]["total_trip_fuel_cost"], 105.0, places=2)

    @mock.patch("routing.services.osrm.requests.get", side_effect=fake_osrm)
    def test_trip_cost_is_null_when_no_station_can_price_it(self, osrm):
        FuelStation.objects.all().delete()
        osrm.side_effect = None
        osrm.return_value.json.return_value = {
            "code": "Ok",
            "routes": [{"distance": 16093.44, "duration": 600, "geometry": {"coordinates": [[-97, 33], [-97, 33.145]]}}],
        }
        data = {"start": "33,-97", "finish": "33.145,-97"}
        body = self.client.get("/api/route/", data).json()
        self.assertIsNone(body["summary"]["total_trip_fuel_cost"])
        self.assertEqual(self.client.get("/api/route/map/", data).status_code, 200)

    def test_requires_both_locations(self):
        self.assertEqual(self.client.get("/api/route/", {"start": "Dallas, TX"}).status_code, 400)


class GeocodingTests(TestCase):
    def test_city_state_resolves_offline(self):
        with mock.patch("routing.services.geocoding.requests.get") as http:
            loc = geocode("Saint Louis, Missouri")
            self.assertFalse(http.called)
        self.assertEqual(loc.source, "census")
        self.assertAlmostEqual(loc.lat, 38.6, delta=0.2)

    def test_us_outline(self):
        inside = {
            "Detroit": (42.3314, -83.0458), "El Paso": (31.7587, -106.4869), "Key West": (24.5551, -81.78),
            "Navy Pier": (41.8917, -87.6043), "Seattle": (47.6062, -122.3321), "Honolulu": (21.3069, -157.8583),
            "Anchorage": (61.2181, -149.9003), "San Ysidro": (32.552, -117.043),
        }
        outside = {
            "Toronto": (43.6532, -79.3832), "Windsor": (42.3149, -83.0364), "Vancouver": (49.2827, -123.1207),
            "Montreal": (45.5019, -73.5674), "Tijuana": (32.5149, -117.0382), "Juarez": (31.6904, -106.4245),
            "London": (51.5, -0.12),
        }
        for name, point in inside.items():
            self.assertTrue(in_usa(*point), name)
        for name, point in outside.items():
            self.assertFalse(in_usa(*point), name)

    def _geocode_with(self, query, country):
        cache.clear()
        with mock.patch("routing.services.geocoding.requests.get") as http:
            http.return_value.json.return_value = [
                {"display_name": "Somewhere", "lat": "41.0", "lon": "-97.0", "address": {"country_code": country}}
            ]
            return geocode(query), http.call_args.kwargs["params"]

    def test_foreign_place_name_is_rejected_not_matched_to_a_us_lookalike(self):
        for query in ("Toronto, ON", "Mexico City", "Tijuana, Mexico"):
            with self.assertRaisesMessage(GeocodingError, "not inside the USA"):
                self._geocode_with(query, "ca")

    def test_us_address_or_zip_is_searched_only_in_the_usa(self):
        for query in ("90210", "90210-1234", "1 Nowhere Rd, Dallas, TX 75201", "dallas tx", "1 Nowhere Rd, Dallas, USA"):
            _, params = self._geocode_with(query, "us")
            self.assertEqual(params.get("countrycodes"), "us", query)
        _, params = self._geocode_with("Dallas", "us")
        self.assertNotIn("countrycodes", params)
