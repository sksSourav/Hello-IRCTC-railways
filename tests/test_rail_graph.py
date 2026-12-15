"""Unit tests for the OSM track graph (synthetic data, no download needed)."""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
from rail_graph import RailGraph, hav  # noqa: E402


def line(coords, **props):
    return {"type": "Feature", "properties": {"railway": "rail", **props},
            "geometry": {"type": "LineString", "coordinates": [[lon, lat] for lat, lon in coords]}}


class RailGraphTest(unittest.TestCase):
    def load(self, feats):
        with tempfile.NamedTemporaryFile("w", suffix=".geojson", delete=False) as f:
            json.dump({"type": "FeatureCollection", "features": feats}, f)
        self.addCleanup(os.remove, f.name)
        return RailGraph.load(f.name)

    def test_route_follows_curved_track(self):
        # a track bending north between two stations 1 degree apart
        g = self.load([line([(20.0, 80.0), (20.3, 80.5), (20.0, 81.0)])])
        r = g.route(g.snap(20.0, 80.0), g.snap(20.0, 81.0), limit_km=200)
        self.assertIsNotNone(r)
        km, pts = r
        self.assertGreater(km, hav(20.0, 80.0, 20.0, 81.0) + 5)  # longer than the straight line
        self.assertTrue(any(abs(pts[i] - 20.3) < 0.01 for i in range(0, len(pts), 2)))  # passes the bend

    def test_parallel_tracks_joined_by_crossover(self):
        # two parallel tracks, a crossover between them in the middle
        g = self.load([
            line([(20.0, 80.0), (20.0, 80.5)]),
            line([(20.0, 80.5), (20.0, 81.0)]),
            line([(20.001, 80.0), (20.001, 80.5)]),
            line([(20.001, 80.5), (20.001, 81.0)]),
            line([(20.0, 80.5), (20.001, 80.5)], service="crossover"),
        ])
        a = g.snap(20.0, 80.0, max_edges=1)
        b = g.snap(20.001, 81.0, max_edges=1)
        self.assertIsNotNone(g.route(a, b, limit_km=150))

    def test_small_mapping_gap_is_bridged(self):
        g = self.load([line([(20.0, 80.0), (20.0, 80.5)]), line([(20.0, 80.5002), (20.0, 81.0)])])
        self.assertEqual(g.bridged, 1)
        self.assertIsNotNone(g.route(g.snap(20.0, 80.0), g.snap(20.0, 81.0), limit_km=150))

    def test_no_route_beyond_limit(self):
        g = self.load([line([(20.0, 80.0), (21.0, 80.0)])])
        self.assertIsNone(g.route(g.snap(20.0, 80.0), g.snap(21.0, 80.0), limit_km=50))

    def test_yard_tracks_are_avoided(self):
        # direct route through a yard vs slightly longer main line
        g = self.load([
            line([(20.0, 80.0), (20.0, 80.2)], service="yard"),
            line([(20.0, 80.0), (20.02, 80.1), (20.0, 80.2)]),
        ])
        km, pts = g.route(g.snap(20.0, 80.0, max_edges=2), g.snap(20.0, 80.2, max_edges=2), limit_km=100)
        self.assertGreater(km, hav(20.0, 80.0, 20.0, 80.2) + 0.1)


if __name__ == "__main__":
    unittest.main()
