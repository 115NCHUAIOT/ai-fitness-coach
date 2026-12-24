from unittest import TestCase
from unittest.mock import MagicMock, patch

import httpx

from backend.openStreet.integrations import facilityProviders, publicToilets
from backend.openStreet.services.facilities import nearby_facilities, route_facilities
from backend.openStreet.services.routes import LookupProblem


def item(lat, lon, kind, name="", **extra):
    tags = {"amenity": "toilets"} if kind == "wc" else {"shop": "convenience"}
    return {"lat": lat, "lon": lon, "tags": {**tags, "name": name, **extra}}


class FacilitySourcesTests(TestCase):
    def setUp(self):
        self.env = patch.dict("os.environ", {"GEOAPIFY_API_KEY": "test-key"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.campus = patch("backend.openStreet.services.facilities._campus_snapshot", return_value=([], None))
        self.campus.start()
        self.addCleanup(self.campus.stop)

    def test_merge_prefers_official_toilet_and_preserves_metadata(self):
        government = [item(25.03, 121.55, "wc", "官方公廁"), item(25.03, 121.55002, "wc", "女廁")]
        geo = [item(25.03001, 121.55, "wc", "OSM 公廁", opening_hours="24/7"),
               item(25.031, 121.55, "shop", "便利商店"),
               item(25.05, 121.55, "shop", "太遠"),
               item(25.03, 121.5505, "wc", "私人", access="private")]
        with (
            patch("backend.openStreet.services.facilities.government_toilets", return_value=(government, "官方")),
            patch("backend.openStreet.services.facilities.geoapify_facilities", return_value=(geo, False, False)) as api,
            patch("backend.openStreet.services.facilities.overpass_facilities") as fallback,
        ):
            result = nearby_facilities(25.03, 121.55)
        self.assertEqual([p["kind"] for p in result["places"]], ["wc", "shop"])
        self.assertEqual(result["places"][0]["name"], "官方公廁")
        self.assertEqual(result["places"][0]["hours"], "24/7")
        self.assertEqual(result["radius_m"], 1000)
        self.assertIn("Geoapify", result["source"])
        self.assertEqual(api.call_args.args[0]["type"], "circle")
        fallback.assert_not_called()

    def test_geo_failure_falls_back_and_partial_results_survive(self):
        government = [item(25.03, 121.55, "wc", "官方公廁")]
        shop = item(25.031, 121.55, "shop", "便利商店")
        with (
            patch("backend.openStreet.services.facilities.government_toilets", return_value=(government, "官方")),
            patch("backend.openStreet.services.facilities.geoapify_facilities", side_effect=httpx.ConnectError("offline")),
            patch("backend.openStreet.services.facilities.overpass_facilities", return_value=([shop], False, False, False)) as fallback,
        ):
            result = nearby_facilities(25.03, 121.55)
            fallback.assert_called_once()
            self.assertEqual(len(result["places"]), 2)
            self.assertIn("Overpass", result["source"])
            fallback.side_effect = httpx.ConnectError("offline")
            result = nearby_facilities(25.03, 121.55)
            self.assertEqual(len(result["places"]), 1)
            self.assertIn("便利商店暫時無法查詢", result["source"])

    def test_no_provider_preserves_503_contract(self):
        with (
            patch("backend.openStreet.services.facilities.government_toilets", return_value=([], None)),
            patch("backend.openStreet.services.facilities.geoapify_facilities", side_effect=ValueError),
            patch("backend.openStreet.services.facilities.overpass_facilities", side_effect=ValueError),
        ):
            with self.assertRaises(LookupProblem) as error:
                nearby_facilities(25.03, 121.55)
            self.assertEqual(error.exception.code, "FACILITIES_UNAVAILABLE")
            self.assertEqual(error.exception.status, 503)

    def test_route_search_preserves_exact_corridor_and_closed_geometry(self):
        coordinates = [(121.55, 25.03), (121.56, 25.03), (121.55, 25.03)]
        results = [item(25.0301, 121.555, "shop"), item(25.035, 121.555, "wc")]
        with (
            patch("backend.openStreet.services.facilities.government_toilets", return_value=([], None)),
            patch("backend.openStreet.services.facilities.geoapify_facilities", return_value=(results, False, False)) as api,
        ):
            result = route_facilities([coordinates])[0]
        self.assertEqual(result["corridor_m"], 150)
        self.assertEqual(result["shops"], 1)
        self.assertEqual(result["toilets"], 0)
        self.assertEqual(api.call_args.args[0]["type"], "rect")

    def test_bundled_government_snapshot_covers_campus(self):
        entries, source = publicToilets.government_toilets((120.67, 24.11, 120.68, 24.13))
        self.assertTrue(entries)
        self.assertIn("建檔", source)
        self.assertTrue(all(e["tags"]["amenity"] == "toilets" for e in entries))


    def test_all_candidates_share_one_facility_query(self):
        routes = [[(121.55, 25.03), (121.56, 25.03)], [(121.55, 25.04), (121.56, 25.04)]]
        results = [item(25.0301, 121.555, "shop"), item(25.0401, 121.555, "wc")]
        with (
            patch("backend.openStreet.services.facilities.government_toilets", return_value=([], None)),
            patch("backend.openStreet.services.facilities.geoapify_facilities", return_value=(results, False, True)) as api,
            patch("backend.openStreet.services.facilities.overpass_facilities", side_effect=ValueError),
        ):
            first, second = route_facilities(routes)
        api.assert_called_once()
        self.assertEqual((first["shops"], first["toilets"]), (1, 0))
        self.assertEqual((second["shops"], second["toilets"]), (0, 1))
        self.assertIn("部分結果", first["source"])

    def test_missing_data_is_not_reported_as_none_nearby(self):
        routes = [[(121.55, 25.03), (121.56, 25.03)]]
        with (
            patch("backend.openStreet.services.facilities.government_toilets", return_value=([], None)),
            patch("backend.openStreet.services.facilities.geoapify_facilities", side_effect=ValueError),
            patch("backend.openStreet.services.facilities.overpass_facilities", side_effect=ValueError),
        ):
            self.assertEqual(route_facilities(routes), [None])
        with (
            patch("backend.openStreet.services.facilities.government_toilets",
                  return_value=([item(25.0301, 121.555, "wc")], "官方")),
            patch("backend.openStreet.services.facilities.geoapify_facilities", side_effect=ValueError),
            patch("backend.openStreet.services.facilities.overpass_facilities", side_effect=ValueError),
        ):
            only_government = route_facilities(routes)[0]
        self.assertEqual((only_government["toilets"], only_government["shops"]), (1, None))


    def test_local_only_search_never_calls_external_services(self):
        with (
            patch("backend.openStreet.services.facilities.government_toilets",
                  return_value=([item(25.0301, 121.555, "wc")], "官方")),
            patch("backend.openStreet.services.facilities.geoapify_facilities") as geo,
            patch("backend.openStreet.services.facilities.overpass_facilities") as overpass,
        ):
            result = route_facilities([[(121.55, 25.03), (121.56, 25.03)]], external=False)[0]
        geo.assert_not_called()
        overpass.assert_not_called()
        self.assertEqual((result["toilets"], result["shops"]), (1, None))


class GeoapifyAdapterTests(TestCase):
    def test_uses_server_header_and_cache_then_stale_on_failure(self):
        with facilityProviders._lock:
            facilityProviders._cache.clear()
            facilityProviders._failures.clear()
        self.addCleanup(facilityProviders._cache.clear)
        self.addCleanup(facilityProviders._failures.clear)
        result = MagicMock()
        result.json.return_value = {"type": "FeatureCollection", "features": [{
            "geometry": {"type": "Point", "coordinates": [121.55, 25.03]},
            "properties": {"categories": ["commercial.convenience"], "name": "便利商店"},
        }]}
        client = MagicMock()
        client.post.return_value = result
        area = {"type": "circle", "lat":25.03, "lon":121.55, "radius":1100}
        with (
            patch.dict("os.environ", {"GEOAPIFY_API_KEY": "test-key"}),
            patch("backend.openStreet.integrations.facilityProviders.httpx.Client") as factory,
            patch("backend.openStreet.integrations.facilityProviders.monotonic", return_value=1) as clock,
        ):
            factory.return_value.__enter__.return_value = client
            places, stale, partial = facilityProviders.geoapify_facilities(area)
            self.assertEqual(places[0]["tags"]["shop"], "convenience")
            self.assertFalse(stale or partial)
            self.assertEqual(factory.call_args.kwargs["headers"], {"x-api-key": "test-key"})
            self.assertNotIn("test-key", str(client.post.call_args))
            facilityProviders.geoapify_facilities(area)
            self.assertEqual(client.post.call_count, 1)
            clock.return_value = facilityProviders.TTL + 2
            client.post.side_effect = httpx.ConnectError("offline")
            places, stale, _ = facilityProviders.geoapify_facilities(area)
            self.assertTrue(stale)
            self.assertTrue(places)
            facilityProviders.geoapify_facilities(area)
            self.assertEqual(client.post.call_count, 2)
