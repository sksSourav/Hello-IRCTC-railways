"""Smoke tests for the API. Run after building the database:

    python scripts/build_db.py
    python -m unittest discover -s tests -v
"""
import gzip
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app.server import app  # noqa: E402


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = app.test_client()

    def test_health(self):
        r = self.c.get("/api/health")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json["status"], "ok")
        self.assertGreater(int(r.json["trains"]), 10000)

    def test_page(self):
        r = self.c.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"Hello-IRCTC-railways", r.data)

    def test_bundles(self):
        for name in ("stations", "trains", "states"):
            r = self.c.get(f"/api/bundle/{name}.json", headers={"Accept-Encoding": "gzip"})
            self.assertEqual(r.status_code, 200, name)
            data = json.loads(gzip.decompress(r.data))
            self.assertTrue(len(data) > 30, name)
            etag = r.headers["ETag"]
            self.assertEqual(self.c.get(f"/api/bundle/{name}.json", headers={"If-None-Match": etag}).status_code, 304)

    def test_shapes_bundle(self):
        r = self.c.get("/api/bundle/shapes.json")
        self.assertEqual(r.status_code, 200)
        self.assertIsInstance(r.json, list)  # empty until data/raw/osm_rail.json.gz is added

    def test_licences(self):
        r = self.c.get("/api/licences")
        self.assertEqual(r.status_code, 200)
        names = " ".join(s["name"] for s in r.json["sources"])
        self.assertIn("OpenStreetMap", names)
        self.assertIn("datameet", names)

    def test_osm_download_matches_build(self):
        has_osm = self.c.get("/api/licences").json["osm_tracks_loaded"]
        r = self.c.get("/api/download/osm-tracks.geojson")
        if not has_osm:
            self.assertEqual(r.status_code, 404)
            return
        self.assertEqual(r.status_code, 200)
        self.assertIn("odbl", r.headers["Link"])
        self.assertEqual(r.json["license"], "ODbL-1.0")
        self.assertIn("OpenStreetMap contributors", r.json["attribution"])
        self.assertGreater(len(r.json["features"]), 0)
        self.assertIn("odbl", self.c.get("/api/bundle/shapes.json").headers["Link"])

    def test_font_is_self_hosted(self):
        r = self.c.get("/fonts/Figtree-Variable.woff2")
        self.assertEqual(r.status_code, 200)
        self.assertNotIn(b"fonts.googleapis.com", self.c.get("/").data)

    def test_train(self):
        r = self.c.get("/api/trains/12951")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json["stops"][0]["code"], "BCT")
        self.assertEqual(r.json["stops"][-1]["code"], "NDLS")
        self.assertEqual(len(r.json["path"]), len(r.json["stops"]) - 1)
        self.assertEqual(self.c.get("/api/trains/99999").status_code, 404)

    def test_station(self):
        r = self.c.get("/api/stations/ST/trains")
        self.assertEqual(r.status_code, 200)
        numbers = {t["number"] for t in r.json["trains"]}
        self.assertIn("22827", numbers)  # Puri - Surat
        self.assertGreater(len(numbers), 300)

    def test_search(self):
        r = self.c.get("/api/stations?q=balangir")
        self.assertEqual(r.json[0]["code"], "BLGR")

    def test_journey(self):
        r = self.c.get("/api/journey?from=PURI&to=ST")
        numbers = {t["number"] for t in r.json}
        self.assertTrue({"22827", "18401", "12843"} <= numbers)
        r = self.c.get("/api/journey?from=BCT&to=NDLS&radius_km=50")
        self.assertGreater(len(r.json), 20)

    def test_bad_input_is_400_not_500(self):
        for url in ("/api/stations?limit=abc", "/api/journey?from=PURI&to=ST&radius_km=x",
                    "/api/journey?from=PURI&to=ST&radius_km=nan"):
            r = self.c.get(url)
            self.assertEqual(r.status_code, 400, url)
            self.assertIn("error", r.json)

    def test_refresh_status(self):
        r = self.c.get("/api/refresh")
        self.assertEqual(r.status_code, 200)
        self.assertIn("next_due", r.json)

    def test_security_headers(self):
        r = self.c.get("/api/health")
        self.assertEqual(r.headers["X-Content-Type-Options"], "nosniff")


if __name__ == "__main__":
    unittest.main()
