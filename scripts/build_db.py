#!/usr/bin/env python3
"""Build the SQLite database (data/railways.db) from the raw source files.

Inputs (data/raw/):
  Train_details_22122017.csv   Indian Railways timetable, Dec 2017 (one row per stop)
  stations_datameet.csv        station coordinates from github.com/datameet/railways (CC0)
  india_states.topo.json       state boundaries from github.com/udit-001/india-maps-data
  osm_rail.json.gz             optional: OpenStreetMap railway tracks (scripts/fetch_osm_rail.py).
                               When present, each stop-to-stop hop is matched to the real track.

Cleaning steps:
  * repairs rows that were split in two by a line break inside a station name
  * maps renamed station codes (CSMT -> CSTM) to their coordinates
  * drops station coordinates that disagree with track distances
  * estimates missing station positions from their distance along the route

Usage:  python scripts/build_db.py [--out data/railways.db]
"""
import argparse
import collections
import gzip
import sys
import csv
import json
import math
import os
import re
import sqlite3
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
ALIAS = {"CSMT": "CSTM"}

SCHEMA = """
PRAGMA journal_mode = OFF;
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE stations (
  id INTEGER PRIMARY KEY,          -- 0-based, stable order used by the bundles
  code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  state TEXT,
  lat REAL, lon REAL,              -- NULL when the position is unknown
  estimated INTEGER NOT NULL DEFAULT 0,
  train_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE trains (
  id INTEGER PRIMARY KEY,
  number TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  source_id INTEGER REFERENCES stations(id),
  dest_id INTEGER REFERENCES stations(id),
  stop_count INTEGER NOT NULL,
  distance_km INTEGER,
  duration_min INTEGER
);
CREATE TABLE stops (
  train_id INTEGER NOT NULL REFERENCES trains(id),
  seq INTEGER NOT NULL,            -- 0-based position on the route
  station_id INTEGER NOT NULL REFERENCES stations(id),
  arrival_min INTEGER,             -- minutes after midnight, NULL at the origin
  departure_min INTEGER,           -- minutes after midnight, NULL at the destination
  day INTEGER NOT NULL,            -- 1 = first day of the journey
  distance_km INTEGER,
  PRIMARY KEY (train_id, seq)
) WITHOUT ROWID;
CREATE INDEX stops_station ON stops(station_id);
CREATE TABLE states (id INTEGER PRIMARY KEY, name TEXT NOT NULL, rings TEXT NOT NULL);
CREATE TABLE segments (            -- track geometry between two consecutive stops (a_id < b_id)
  a_id INTEGER NOT NULL REFERENCES stations(id),
  b_id INTEGER NOT NULL REFERENCES stations(id),
  timetable_km INTEGER,            -- distance from the timetable
  track_km REAL,                   -- length of the matched OSM track path, NULL if not matched
  shape TEXT,                      -- JSON [lat*1e5, lon*1e5, then deltas...] from a to b
  PRIMARY KEY (a_id, b_id)
) WITHOUT ROWID;
"""


def hav(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def tmin(s):
    try:
        h, m, _ = s.split(":")
        return int(h) * 60 + int(m)
    except ValueError:
        return None


def nice(s):
    s = s.strip()
    if s.upper() == s:
        s = s.title()
    s = re.sub(r"\bJn\.?$", "Jn", s)
    return re.sub(r"\b(Csmt|Cst|Ltt)\b", lambda m: m.group(0).upper(), s)


def read_timetable(path):
    raw = list(csv.reader(open(path, encoding="utf-8", errors="replace")))[1:]
    rows = []
    for r in raw:
        if r and r[0] == "K" and rows:  # continuation of a row split inside a station name
            p = rows[-1]
            rows[-1] = p[:4] + [p[4] + "K"] + r[1:8]
            continue
        if len(r) >= 12:
            rows.append(r)
    trains = collections.OrderedDict()
    names = {}
    for r in rows:
        num = r[0].strip().zfill(5)
        t = trains.setdefault(num, {"num": num, "name": r[1].strip(), "stops": []})
        try:
            seq = int(r[2])
        except ValueError:
            continue
        code = r[3].strip().upper()
        names.setdefault(code, r[4].strip())
        try:
            dist = int(float(r[7]))
        except ValueError:
            dist = None
        t["stops"].append([seq, code, tmin(r[5]), tmin(r[6]), dist])
    for t in trains.values():
        t["stops"].sort()
        dedup = []
        for s in t["stops"]:
            if not dedup or dedup[-1][1] != s[1]:
                dedup.append(s)
        t["stops"] = dedup
    return trains, names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "data", "railways.db"))
    out = ap.parse_args().out

    trains, td_names = read_timetable(os.path.join(RAW, "Train_details_22122017.csv"))

    coords, dm_name, dm_state = {}, {}, {}
    for r in csv.DictReader(open(os.path.join(RAW, "stations_datameet.csv"), encoding="utf-8")):
        if r["lat"]:
            coords[r["code"]] = (float(r["lat"]), float(r["lon"]))
        dm_name[r["code"]] = r["name"]
        dm_state[r["code"]] = r["state"]

    def C(c):
        return coords.get(c) or coords.get(ALIAS.get(c, ""))

    # drop coordinates that disagree with track distance more often than they agree
    for _ in range(3):
        good, bad = collections.Counter(), collections.Counter()
        for t in trains.values():
            st = t["stops"]
            for i in range(1, len(st)):
                a, b = st[i - 1], st[i]
                A, B = C(a[1]), C(b[1])
                if not A or not B or a[4] is None or b[4] is None:
                    continue
                ok = hav(A, B) <= abs(b[4] - a[4]) * 1.5 + 25
                for c in (a[1], b[1]):
                    (good if ok else bad)[c] += 1
        drop = [c for c in bad if bad[c] > good[c]]
        for c in drop:
            coords.pop(c, None)
            coords.pop(ALIAS.get(c, ""), None)
        if not drop:
            break

    # estimate missing positions from distance along the route
    acc = collections.defaultdict(list)
    for t in trains.values():
        st = t["stops"]
        for i, (_, c, _, _, ds) in enumerate(st):
            if C(c) or ds is None:
                continue
            j = i - 1
            while j >= 0 and not C(st[j][1]):
                j -= 1
            k = i + 1
            while k < len(st) and not C(st[k][1]):
                k += 1
            if j >= 0 and k < len(st) and st[j][4] is not None and st[k][4] is not None and st[k][4] > st[j][4]:
                f = min(1, max(0, (ds - st[j][4]) / (st[k][4] - st[j][4])))
                A, B = C(st[j][1]), C(st[k][1])
                if math.hypot(A[0] - B[0], A[1] - B[1]) < 3:
                    acc[c].append((A[0] + (B[0] - A[0]) * f, A[1] + (B[1] - A[1]) * f))
    estimated = set()
    for c, v in acc.items():
        coords[c] = (sum(x for x, _ in v) / len(v), sum(y for _, y in v) / len(v))
        estimated.add(c)

    codes = sorted({s[1] for t in trains.values() for s in t["stops"]})
    sid = {c: i for i, c in enumerate(codes)}
    count = collections.Counter(s[1] for t in trains.values() for s in t["stops"])

    if os.path.exists(out):
        os.remove(out)
    db = sqlite3.connect(out)
    db.executescript(SCHEMA)
    for c in codes:
        p = C(c)
        name = dm_name.get(c) or dm_name.get(ALIAS.get(c, "")) or td_names.get(c, c)
        db.execute(
            "INSERT INTO stations VALUES (?,?,?,?,?,?,?,?)",
            (sid[c], c, nice(name), dm_state.get(c) or dm_state.get(ALIAS.get(c, "")) or None,
             round(p[0], 5) if p else None, round(p[1], 5) if p else None, int(c in estimated), count[c]),
        )

    tid = 0
    for t in sorted(trains.values(), key=lambda t: t["num"]):
        st = t["stops"]
        if len(st) < 2:
            continue
        day, prev, rows = 1, None, []
        for i, (_, c, a, d, ds) in enumerate(st):
            if i == 0:
                a = None
            if i == len(st) - 1:
                d = None
            for m in (a, d):
                if m is not None:
                    if prev is not None and m < prev:
                        day += 1
                    prev = m
            rows.append((tid, i, sid[c], a, d, day, ds))
        first_dep, last_arr = st[0][3], st[-1][2]
        duration = (day - 1) * 1440 + last_arr - first_dep if first_dep is not None and last_arr is not None else None
        db.execute(
            "INSERT INTO trains VALUES (?,?,?,?,?,?,?,?)",
            (tid, t["num"], t["name"], sid[st[0][1]], sid[st[-1][1]], len(st), st[-1][4], duration),
        )
        db.executemany("INSERT INTO stops VALUES (?,?,?,?,?,?,?)", rows)
        tid += 1

    topo = json.load(open(os.path.join(RAW, "india_states.topo.json")))
    sc, tl = topo["transform"]["scale"], topo["transform"]["translate"]
    arcs = []
    for a in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in a:
            x += dx
            y += dy
            pts.append((round(x * sc[0] + tl[0], 3), round(y * sc[1] + tl[1], 3)))
        arcs.append(pts)

    def ring(ix):
        out_pts = []
        for i in ix:
            p = arcs[i] if i >= 0 else arcs[~i][::-1]
            out_pts += p[1:] if out_pts else p
        return [c for pt in out_pts for c in pt]

    for i, g in enumerate(topo["objects"]["states"]["geometries"]):
        polys = g["arcs"] if g["type"] == "MultiPolygon" else [g["arcs"]]
        rings = [ring(r) for p in polys for r in p]
        db.execute("INSERT INTO states VALUES (?,?,?)", (i, g["properties"].get("st_nm"), json.dumps(rings, separators=(",", ":"))))

    meta_osm = match_tracks(db)
    meta = {
        "timetable_source": "Train_details_22122017.csv (Indian Railways, Dec 2017)",
        "coordinates_source": "github.com/datameet/railways (CC0)",
        "boundaries_source": "github.com/udit-001/india-maps-data",
        "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "trains": str(tid),
        "stations": str(len(codes)),
        "estimated_positions": str(len(estimated)),
        "missing_positions": str(sum(1 for c in codes if not C(c))),
        **meta_osm,
    }
    db.executemany("INSERT INTO meta VALUES (?,?)", meta.items())
    db.commit()
    db.execute("VACUUM")
    db.close()
    print(json.dumps(meta, indent=2))


def match_tracks(db):
    """Match each stop-to-stop hop to a path on the OpenStreetMap track graph, if the OSM file exists."""
    path = os.path.join(RAW, "osm_rail.json.gz")
    if not os.path.exists(path):
        print("no data/raw/osm_rail.json.gz: routes will be drawn as straight lines between stops")
        return {"track_shapes": "none (straight lines)"}
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from rail_graph import RailGraph, simplify

    t0 = time.time()
    with gzip.open(path, "rt", encoding="utf-8") as f:
        head = json.load(f)
    head.pop("ways", None)
    g = RailGraph.load(path)
    print(f"track graph: {len(g.edges)} edges, {g.total_km:,.0f} km, {g.bridged} small gaps bridged ({time.time() - t0:.0f}s)")

    pos = {r[0]: (r[1], r[2]) for r in db.execute("SELECT id,lat,lon FROM stations WHERE lat IS NOT NULL")}
    snaps = {}
    pairs = collections.defaultdict(list)
    for a, b, ka, kb in db.execute(
            "SELECT x.station_id,y.station_id,x.distance_km,y.distance_km FROM stops x "
            "JOIN stops y ON y.train_id=x.train_id AND y.seq=x.seq+1"):
        if a == b:
            continue
        key = (a, b) if a < b else (b, a)
        pairs[key].append(abs(kb - ka) if ka is not None and kb is not None else None)
    ok = 0
    for n, ((a, b), ds) in enumerate(pairs.items(), 1):
        if n % 2000 == 0:
            print(f"  matched {ok}/{n} hops ({time.time() - t0:.0f}s)", flush=True)
        ds = sorted(d for d in ds if d is not None)
        d = ds[len(ds) // 2] if ds else None
        shape, km = None, None
        if a in pos and b in pos:
            for s in (a, b):
                if s not in snaps:
                    snaps[s] = g.snap(*pos[s], radius_km=2.0)
            straight = hav(pos[a], pos[b])
            limit = (d * 1.3 + 5) if d else straight * 1.6 + 5
            r = g.route(snaps[a], snaps[b], limit)
            if r and (d is None or abs(r[0] - d) <= d * 0.2 + 3):
                km, pts = r
                pts = simplify(pts, 0.0002)
                enc, plat, plon = [], 0, 0
                for k in range(0, len(pts), 2):
                    la, lo = round(pts[k] * 1e5), round(pts[k + 1] * 1e5)
                    enc += (la - plat, lo - plon)
                    plat, plon = la, lo
                shape = json.dumps(enc, separators=(",", ":"))
                ok += 1
        db.execute("INSERT INTO segments VALUES (?,?,?,?,?)", (a, b, d, round(km, 2) if km else None, shape))
    pct = 100 * ok / max(1, len(pairs))
    print(f"track shapes: {ok} of {len(pairs)} stop-to-stop hops ({pct:.1f}%) in {time.time() - t0:.0f}s")
    return {"track_shapes": f"{ok} of {len(pairs)} hops ({pct:.1f}%)",
            "track_source": head.get("source", ""), "track_fetched": head.get("fetched", ""),
            "track_attribution": head.get("attribution", "(c) OpenStreetMap contributors, ODbL 1.0")}


if __name__ == "__main__":
    main()
