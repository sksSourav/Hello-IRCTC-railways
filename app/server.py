"""Hello-IRCTC-railways: web server and JSON API on top of the SQLite database.

Run locally:   python -m app.server            (http://localhost:8000)
Production:    gunicorn -w 2 -b 0.0.0.0:8000 app.server:app
"""
import gzip
import hashlib
import json
import math
import mimetypes
import os
import sqlite3
import sys
from functools import lru_cache

from app import refresh
from flask import Flask, Response, abort, g, jsonify, request, send_from_directory

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.environ.get("RAIL_DB", os.path.join(ROOT, "data", "railways.db"))
STATIC = os.path.join(ROOT, "app", "static")

app = Flask(__name__, static_folder=None)
mimetypes.add_type("font/woff2", ".woff2")

ODBL_URL = "https://opendatacommons.org/licenses/odbl/1-0/"
OSM_ATTRIBUTION = "\u00a9 OpenStreetMap contributors"
OSM_NOTICE = ("Track geometry contains information from OpenStreetMap (https://www.openstreetmap.org/copyright), "
              "\u00a9 OpenStreetMap contributors, made available under the Open Database License (ODbL) 1.0 "
              "(" + ODBL_URL + "). The derived track data is available under the same licence at /api/download/osm-tracks.geojson.")

SOURCES = [
    {"name": "Indian Railways timetable (Train_details_22122017.csv)", "used_for": "trains, stops, times, distances",
     "licence": "supplied by the project owner; provenance and licence to be confirmed (the format matches the timetable releases on data.gov.in)",
     "url": "https://www.data.gov.in/catalog/indian-railways-train-time-table"},
    {"name": "datameet/railways station coordinates", "used_for": "station positions", "licence": "CC0 1.0",
     "url": "https://github.com/datameet/railways"},
    {"name": "udit-001/india-maps-data state boundaries", "used_for": "state borders on the map",
     "licence": "no licence stated by the author", "url": "https://github.com/udit-001/india-maps-data"},
    {"name": "OpenStreetMap railway tracks (optional)", "used_for": "route shapes along real tracks",
     "licence": "ODbL 1.0, " + OSM_ATTRIBUTION, "url": "https://www.openstreetmap.org/copyright"},
    {"name": "Figtree typeface", "used_for": "page font", "licence": "SIL Open Font License 1.1",
     "url": "https://github.com/erikdkennedy/figtree"},
]


def int_arg(name, default, lo, hi):
    try:
        v = int(request.args.get(name, default))
    except ValueError:
        abort(400, f"{name} must be an integer")
    return max(lo, min(v, hi))


def float_arg(name, default, lo, hi):
    try:
        v = float(request.args.get(name, default))
    except ValueError:
        abort(400, f"{name} must be a number")
    if v != v:  # NaN
        abort(400, f"{name} must be a number")
    return max(lo, min(v, hi))


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    if request.path.startswith("/fonts/"):
        resp.headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
    return resp


def db():
    if "db" not in g:
        if not os.path.exists(DB_PATH):
            abort(503, "Database not built. Run: python scripts/build_db.py")
        g.db = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    con = g.pop("db", None)
    if con is not None:
        con.close()


# ---------- compact bundles used by the map page (built once, cached, gzipped) ----------

def _bundle(payload):
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()
    return raw, gzip.compress(raw, 6), hashlib.sha1(raw).hexdigest()[:16]


@lru_cache(maxsize=16)
def _bundle_cached(name, version):
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        if name == "stations":
            rows = con.execute(
                "SELECT code,name,lat,lon,COALESCE(state,''),estimated,train_count FROM stations ORDER BY id").fetchall()
            return _bundle([list(r) for r in rows])
        if name == "trains":
            out, cur = [], None
            for tid, num, nm, sid, a, d, km in con.execute(
                    "SELECT t.id,t.number,t.name,s.station_id,s.arrival_min,s.departure_min,s.distance_km "
                    "FROM stops s JOIN trains t ON t.id=s.train_id ORDER BY t.id,s.seq"):
                if cur is None or cur[0] != num:
                    cur = [num, nm, []]
                    out.append(cur)
                cur[2] += [sid, -1 if a is None else a, -1 if d is None else d, -1 if km is None else km]
            return _bundle(out)
        if name == "shapes":
            return _bundle([[a, b, json.loads(sh)] for a, b, sh in con.execute(
                "SELECT a_id,b_id,shape FROM segments WHERE shape IS NOT NULL ORDER BY a_id,b_id")])
        if name == "states":
            return _bundle([{"n": n, "r": json.loads(r)} for n, r in con.execute("SELECT name,rings FROM states ORDER BY id")])
    finally:
        con.close()
    raise KeyError(name)


def bundle(name):
    """Cached per database file version, so a refreshed database is picked up without a restart."""
    try:
        version = os.stat(DB_PATH).st_mtime_ns
    except OSError:
        abort(503, "Database not built. Run: python scripts/build_db.py")
    return _bundle_cached(name, version)


def osm_headers(resp):
    resp.headers["Link"] = f'<{ODBL_URL}>; rel="license"'
    resp.headers["X-Data-Attribution"] = "(c) OpenStreetMap contributors, ODbL 1.0"
    return resp


def send_bundle(name):
    raw, gz, etag = bundle(name)
    if request.if_none_match.contains(etag):
        return Response(status=304)
    use_gz = "gzip" in request.headers.get("Accept-Encoding", "")
    resp = Response(gz if use_gz else raw, mimetype="application/json")
    if use_gz:
        resp.headers["Content-Encoding"] = "gzip"
    resp.headers["Vary"] = "Accept-Encoding"
    resp.headers["X-Uncompressed-Length"] = str(len(raw))
    resp.headers["Access-Control-Expose-Headers"] = "X-Uncompressed-Length"
    resp.set_etag(etag)
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return osm_headers(resp) if name == "shapes" else resp


@app.get("/api/bundle/<name>.json")
def api_bundle(name):
    if name not in ("stations", "trains", "states", "shapes"):
        abort(404)
    if not os.path.exists(DB_PATH):
        abort(503, "Database not built. Run: python scripts/build_db.py")
    return send_bundle(name)


# ---------- query API ----------

def fm(m):
    return None if m is None else f"{m // 60 % 24:02d}:{m % 60:02d}"


def station_by_code(code):
    row = db().execute("SELECT * FROM stations WHERE code=?", (code.upper(),)).fetchone()
    if not row:
        abort(404, f"Unknown station {code}")
    return row


@app.get("/api/health")
def health():
    meta = dict(db().execute("SELECT key,value FROM meta").fetchall())
    return jsonify(status="ok", **meta, licences="/api/licences")


def has_osm():
    return db().execute("SELECT 1 FROM segments WHERE shape IS NOT NULL LIMIT 1").fetchone() is not None


@app.get("/api/refresh")
def refresh_status():
    """When the track data and database were last refreshed and when the next refresh is due."""
    return jsonify(refresh.status())


@app.get("/api/licences")
def licences():
    return jsonify(sources=SOURCES, osm_tracks_loaded=has_osm(), osm_notice=OSM_NOTICE if has_osm() else None,
                   downloads={"osm_tracks_geojson": "/api/download/osm-tracks.geojson",
                              "osm_tracks_source": "/api/download/osm_rail.json.gz"})


@app.get("/api/download/osm-tracks.geojson")
def download_osm_tracks():
    """The OSM-derived track geometry (a Derivative Database under the ODbL), offered under the ODbL."""
    if not has_osm():
        abort(404, "No OpenStreetMap track data in this build")
    feats = []
    for a, b, tkm, km, sh in db().execute(
            "SELECT sa.code,sb.code,s.timetable_km,s.track_km,s.shape FROM segments s "
            "JOIN stations sa ON sa.id=s.a_id JOIN stations sb ON sb.id=s.b_id WHERE s.shape IS NOT NULL"):
        enc, pts, la, lo = json.loads(sh), [], 0, 0
        for i in range(0, len(enc), 2):
            la += enc[i]
            lo += enc[i + 1]
            pts.append([lo / 1e5, la / 1e5])
        feats.append({"type": "Feature", "properties": {"from": a, "to": b, "track_km": km, "timetable_km": tkm},
                      "geometry": {"type": "LineString", "coordinates": pts}})
    body = json.dumps({"type": "FeatureCollection", "license": "ODbL-1.0", "license_url": ODBL_URL,
                       "attribution": OSM_ATTRIBUTION, "notice": OSM_NOTICE, "features": feats},
                      separators=(",", ":"), ensure_ascii=False)
    resp = Response(body, mimetype="application/geo+json")
    resp.headers["Content-Disposition"] = 'attachment; filename="india-rail-osm-tracks.geojson"'
    return osm_headers(resp)


@app.get("/api/download/osm_rail.json.gz")
def download_osm_source():
    """The extracted OpenStreetMap railway tracks used for matching, offered under the ODbL."""
    path = os.path.join(ROOT, "data", "raw", "osm_rail.json.gz")
    if not os.path.exists(path):
        abort(404, "No OpenStreetMap track file in this build")
    resp = send_from_directory(os.path.dirname(path), "osm_rail.json.gz", as_attachment=True,
                               mimetype="application/gzip")
    return osm_headers(resp)


@app.get("/api/stations")
def stations():
    q = request.args.get("q", "").strip()
    limit = int_arg("limit", 20, 1, 200)
    if not q:
        rows = db().execute("SELECT code,name,state,lat,lon,train_count FROM stations ORDER BY train_count DESC LIMIT ?", (limit,))
    else:
        rows = db().execute(
            "SELECT code,name,state,lat,lon,train_count FROM stations WHERE code=? OR name LIKE ? "
            "ORDER BY code<>?, train_count DESC LIMIT ?", (q.upper(), f"%{q}%", q.upper(), limit))
    return jsonify([dict(r) for r in rows])


@app.get("/api/trains/<number>")
def train(number):
    t = db().execute("SELECT * FROM trains WHERE number=?", (number.zfill(5),)).fetchone()
    if not t:
        abort(404, f"Unknown train {number}")
    stops = db().execute(
        "SELECT s.seq,st.code,st.name,st.lat,st.lon,s.arrival_min,s.departure_min,s.day,s.distance_km "
        "FROM stops s JOIN stations st ON st.id=s.station_id WHERE s.train_id=? ORDER BY s.seq", (t["id"],))
    stops = stops.fetchall()
    path, osm = [], False
    for x, y in zip(stops, stops[1:]):
        pts, from_osm = hop_shape(x["code"], y["code"])
        path.append(pts)
        osm = osm or from_osm
    resp = jsonify(number=t["number"], name=t["name"], distance_km=t["distance_km"], duration_min=t["duration_min"],
                   path=path, path_attribution=OSM_NOTICE if osm else None,
                   stops=[{"seq": r["seq"], "code": r["code"], "name": r["name"], "lat": r["lat"], "lon": r["lon"],
                           "arrival": fm(r["arrival_min"]), "departure": fm(r["departure_min"]), "day": r["day"],
                           "distance_km": r["distance_km"]} for r in stops])
    return osm_headers(resp) if osm else resp


def hop_shape(code_a, code_b):
    """([[lat, lon], ...], from_osm): the OSM track between two stops, or a straight line if not matched."""
    a = db().execute("SELECT id,lat,lon FROM stations WHERE code=?", (code_a,)).fetchone()
    b = db().execute("SELECT id,lat,lon FROM stations WHERE code=?", (code_b,)).fetchone()
    lo, hi = sorted((a["id"], b["id"]))
    row = db().execute("SELECT shape FROM segments WHERE a_id=? AND b_id=?", (lo, hi)).fetchone()
    if row and row["shape"]:
        enc, pts, la, ln = json.loads(row["shape"]), [], 0, 0
        for i in range(0, len(enc), 2):
            la += enc[i]
            ln += enc[i + 1]
            pts.append([la / 1e5, ln / 1e5])
        return (pts if a["id"] == lo else pts[::-1]), True
    straight = [[a["lat"], a["lon"]], [b["lat"], b["lon"]]] if a["lat"] is not None and b["lat"] is not None else []
    return straight, False


@app.get("/api/stations/<code>/trains")
def station_trains(code):
    s = station_by_code(code)
    rows = db().execute(
        "SELECT t.number,t.name,s.seq,t.stop_count,s.arrival_min,s.departure_min,s.day,"
        "  (SELECT code FROM stations WHERE id=t.source_id) AS src,(SELECT code FROM stations WHERE id=t.dest_id) AS dst "
        "FROM stops s JOIN trains t ON t.id=s.train_id WHERE s.station_id=? "
        "ORDER BY COALESCE(s.departure_min,s.arrival_min)", (s["id"],))
    return jsonify(station=dict(s), trains=[{
        "number": r["number"], "name": r["name"], "from": r["src"], "to": r["dst"],
        "arrival": fm(r["arrival_min"]), "departure": fm(r["departure_min"]), "day": r["day"],
        "role": "start" if r["seq"] == 0 else "end" if r["seq"] == r["stop_count"] - 1 else "stop"} for r in rows])


def hav(a_lat, a_lon, b_lat, b_lon):
    la1, lo1, la2, lo2 = map(math.radians, (a_lat, a_lon, b_lat, b_lon))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def nearby(s, radius):
    out = {s["id"]: 0.0}
    if radius <= 0 or s["lat"] is None:
        return out
    d_lat, d_lon = radius / 100, radius / 90
    for r in db().execute("SELECT id,lat,lon FROM stations WHERE lat BETWEEN ? AND ? AND lon BETWEEN ? AND ?",
                          (s["lat"] - d_lat, s["lat"] + d_lat, s["lon"] - d_lon, s["lon"] + d_lon)):
        d = hav(s["lat"], s["lon"], r["lat"], r["lon"])
        if d <= radius:
            out.setdefault(r["id"], d)
    return out


@app.get("/api/journey")
def journey():
    a = station_by_code(request.args.get("from", ""))
    b = station_by_code(request.args.get("to", ""))
    radius = float_arg("radius_km", 0, 0, 200)
    na, nb = nearby(a, radius), nearby(b, radius)
    qa, qb = ",".join("?" * len(na)), ",".join("?" * len(nb))
    rows = db().execute(
        f"SELECT x.train_id,x.seq AS i,y.seq AS j,x.station_id AS sa,y.station_id AS sb,"
        f" x.departure_min AS dep,y.arrival_min AS arr,x.day AS dday,y.day AS aday,"
        f" y.distance_km-x.distance_km AS km FROM stops x JOIN stops y ON y.train_id=x.train_id AND y.seq>x.seq "
        f"WHERE x.station_id IN ({qa}) AND y.station_id IN ({qb})", [*na, *nb]).fetchall()
    best = {}
    for r in rows:
        score = na[r["sa"]] + nb[r["sb"]]
        cur = best.get(r["train_id"])
        if cur is None or (score, r["j"] - r["i"]) < (cur[0], cur[1]["j"] - cur[1]["i"]):
            best[r["train_id"]] = (score, r)
    names = {r["id"]: r for r in db().execute(
        f"SELECT id,number,name FROM trains WHERE id IN ({','.join('?' * len(best))})", list(best))} if best else {}
    codes = {r["id"]: (r["code"], r["name"]) for r in db().execute(
        f"SELECT id,code,name FROM stations WHERE id IN ({','.join('?' * (len(na) + len(nb)))})", [*na, *nb])}
    out = []
    for tid, (score, r) in best.items():
        dur = (r["aday"] - r["dday"]) * 1440 + r["arr"] - r["dep"] if r["arr"] is not None and r["dep"] is not None else None
        out.append({"number": names[tid]["number"], "name": names[tid]["name"],
                    "board": codes[r["sa"]][0], "board_name": codes[r["sa"]][1], "board_offset_km": round(na[r["sa"]], 1),
                    "alight": codes[r["sb"]][0], "alight_name": codes[r["sb"]][1], "alight_offset_km": round(nb[r["sb"]], 1),
                    "departure": fm(r["dep"]), "arrival": fm(r["arr"]), "duration_min": dur, "distance_km": r["km"],
                    "stops_between": r["j"] - r["i"] - 1})
    out.sort(key=lambda x: (x["departure"] or ""))
    return jsonify(out)


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(503)
def err(e):
    if request.path.startswith("/api/"):
        return jsonify(error=e.description), e.code
    return e


# ---------- web page ----------

@app.get("/")
def index():
    return send_from_directory(STATIC, "index.html")


@app.get("/<path:path>")
def static_files(path):
    return send_from_directory(STATIC, path)


if "unittest" not in sys.modules:  # the periodic refresh is not started inside the test run
    refresh.start(DB_PATH)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)), debug=False)
