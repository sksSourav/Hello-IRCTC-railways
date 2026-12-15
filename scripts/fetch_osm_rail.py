#!/usr/bin/env python3
"""Download India's railway tracks from OpenStreetMap and save them as data/raw/osm_rail.json.gz.

Two ways to get the data:

1) Overpass API (default, needs internet, takes 20-60 minutes, no extra software):
       python scripts/fetch_osm_rail.py
   Downloads railway=rail ways tile by tile (cached in data/osm_cache/, so it can be resumed).

2) From a file you already have (Overpass JSON, or GeoJSON such as a HOT OSM export or an osmium export):
       osmium tags-filter india-latest.osm.pbf w/railway=rail -o rail.osm.pbf
       osmium export rail.osm.pbf -o rail.geojson
       python scripts/fetch_osm_rail.py --from-file rail.geojson

Then rebuild the database: python scripts/build_db.py

OpenStreetMap data is (c) OpenStreetMap contributors and licensed under the ODbL 1.0
(https://www.openstreetmap.org/copyright). Keep that attribution wherever the map is shown.
"""
import argparse
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rail_graph import cost_factor, keep_way, read_ways, simplify  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "data", "raw", "osm_rail.json.gz")
CACHE = os.path.join(ROOT, "data", "osm_cache")
MAX_AGE = None  # seconds; cached tiles older than this are downloaded again (set by --cache-max-age-days)
INDIA = (6.5, 68.0, 37.5, 97.5)  # south, west, north, east
QUERY = '[out:json][timeout:300];way["railway"="rail"]({s},{w},{n},{e});out geom qt;'


def state_boxes():
    path = os.path.join(ROOT, "data", "raw", "india_states.topo.json")
    topo = json.load(open(path))
    sc, tl = topo["transform"]["scale"], topo["transform"]["translate"]
    boxes = []
    for g in topo["objects"]["states"]["geometries"]:
        arcs = [i for poly in (g["arcs"] if g["type"] == "MultiPolygon" else [g["arcs"]]) for ring in poly for i in ring]
        xs, ys = [], []
        for i in arcs:
            x = y = 0
            for dx, dy in topo["arcs"][i if i >= 0 else ~i]:
                x += dx
                y += dy
                xs.append(x * sc[0] + tl[0])
                ys.append(y * sc[1] + tl[1])
        boxes.append((min(ys), min(xs), max(ys), max(xs)))
    return boxes


def tiles(step):
    boxes = state_boxes()
    s = INDIA[0]
    while s < INDIA[2]:
        w = INDIA[1]
        while w < INDIA[3]:
            t = (s, w, min(s + step, INDIA[2]), min(w + step, INDIA[3]))
            if any(t[0] < b[2] and t[2] > b[0] and t[1] < b[3] and t[3] > b[1] for b in boxes):
                yield t
            w += step
        s += step


def fetch_tile(url, t, depth=0):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, "tile_%.2f_%.2f_%.2f_%.2f.json.gz" % t)
    if os.path.exists(path) and (MAX_AGE is None or time.time() - os.path.getmtime(path) < MAX_AGE):
        with gzip.open(path, "rt") as f:
            return json.load(f)["elements"]
    q = QUERY.format(s=t[0], w=t[1], n=t[2], e=t[3])
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(),
                                         headers={"User-Agent": "Hello-IRCTC-railways/1.0 (railway map project)"})
            with urllib.request.urlopen(req, timeout=400) as r:
                data = json.load(r)
            if "remark" in data and "runtime error" in data["remark"]:
                raise RuntimeError(data["remark"])
            with gzip.open(path + ".tmp", "wt") as f:
                json.dump(data, f)
            os.replace(path + ".tmp", path)  # a killed download never leaves a half-written tile
            return data["elements"]
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503, 504):
                wait = 30 * (attempt + 1)
                print(f"    server busy ({e.code}), waiting {wait}s", flush=True)
                time.sleep(wait)
                continue
            raise
        except (RuntimeError, TimeoutError, ValueError, urllib.error.URLError) as e:
            if depth < 2:  # too big or too slow: split into four smaller tiles
                print(f"    {e}; splitting tile", flush=True)
                ms, mw = (t[0] + t[2]) / 2, (t[1] + t[3]) / 2
                out = []
                for sub in ((t[0], t[1], ms, mw), (t[0], mw, ms, t[3]), (ms, t[1], t[2], mw), (ms, mw, t[2], t[3])):
                    out += fetch_tile(url, sub, depth + 1)
                return out
            time.sleep(20)
    raise SystemExit(f"Could not download tile {t}")


def write_compact(ways, source):
    """ways: list of (points [(key, lat, lon)], cost factor). Keeps ids only where ways meet."""
    count = {}
    for pts, _ in ways:
        for i, (k, _, _) in enumerate(pts):
            count[k] = count.get(k, 0) + (1 if i in (0, len(pts) - 1) else 2)
    out = []
    for pts, f in ways:
        # split at shared nodes, simplify each piece (~10 m), keep the shared nodes exactly
        ids, coords = [], []
        start = 0
        for i in range(1, len(pts)):
            if i == len(pts) - 1 or count.get(pts[i][0], 0) != 2:
                flat = [c for _, la, lo in pts[start:i + 1] for c in (la, lo)]
                flat = simplify(flat, 0.0001)
                n = len(flat) // 2
                for j in range(0 if not coords else 1, n):
                    k = pts[start][0] if j == 0 else pts[i][0] if j == n - 1 else None
                    ids.append(0 if k is None else k if isinstance(k, int) else -(abs(hash(k[1:])) % 10 ** 15) - 1)
                    coords.append((round(flat[2 * j] * 1e6), round(flat[2 * j + 1] * 1e6)))
                start = i
        if len(coords) < 2:
            continue
        deltas, plat, plon = [], 0, 0
        for la, lo in coords:
            deltas += (la - plat, lo - plon)
            plat, plon = la, lo
        w = {"n": ids, "c": deltas}
        if f != 1.0:
            w["f"] = f
        out.append(w)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with gzip.open(OUT + ".tmp", "wt", encoding="utf-8") as fh:
        json.dump({"format": "india-rail-routes/osm-rail-1",
                   "attribution": "(c) OpenStreetMap contributors, ODbL 1.0",
                   "license": "ODbL-1.0", "license_url": "https://opendatacommons.org/licenses/odbl/1-0/",
                   "notice": "Contains information from OpenStreetMap (https://www.openstreetmap.org/copyright), "
                             "which is made available here under the Open Database License (ODbL).",
                   "source": source, "fetched": time.strftime("%Y-%m-%d"), "ways": out}, fh, separators=(",", ":"))
    os.replace(OUT + ".tmp", OUT)  # the previous track file stays in place until the new one is complete
    print(f"wrote {OUT}: {len(out)} ways, {os.path.getsize(OUT) / 1e6:.1f} MB")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from-file", nargs="+", help="Overpass JSON or GeoJSON file(s) instead of downloading")
    ap.add_argument("--overpass", default="https://overpass-api.de/api/interpreter")
    ap.add_argument("--tile", type=float, default=2.0, help="tile size in degrees (default 2)")
    ap.add_argument("--cache-max-age-days", type=float, help="download cached tiles again when older than this (default: reuse any cached tile)")
    a = ap.parse_args()
    global MAX_AGE
    if a.cache_max_age_days is not None:
        MAX_AGE = a.cache_max_age_days * 86400

    if a.from_file:
        ways = [w for p in a.from_file for w in read_ways(p)]
        write_compact(ways, "file: " + ", ".join(os.path.basename(p) for p in a.from_file))
        return

    tl = list(tiles(a.tile))
    seen, ways = set(), []
    for i, t in enumerate(tl, 1):
        print(f"[{i}/{len(tl)}] tile {t}", flush=True)
        for e in fetch_tile(a.overpass, t):
            if e.get("type") != "way" or e["id"] in seen or not keep_way(e.get("tags")) or "geometry" not in e:
                continue
            seen.add(e["id"])
            pts = [(nid, g["lat"], g["lon"]) for nid, g in zip(e["nodes"], e["geometry"]) if g]
            if len(pts) >= 2:
                ways.append((pts, cost_factor(e.get("tags"))))
        time.sleep(1)
    write_compact(ways, "Overpass API " + a.overpass)


if __name__ == "__main__":
    main()
