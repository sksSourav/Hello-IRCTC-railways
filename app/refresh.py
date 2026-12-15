"""Periodic refresh of the OpenStreetMap track data and the database, run inside the web server.

Every RAIL_REFRESH_DAYS days (default 30, 0 = off) a background thread:
  1. downloads India's railway tracks tile by tile (scripts/fetch_osm_rail.py),
  2. builds a NEW database next to the live one (railways.db.new),
  3. checks the new database,
  4. swaps it in atomically. The old database is kept as railways.db.prev.

Until step 4 the live database is never touched, so visitors always see complete data. If anything fails the
live database stays as it is and the next attempt is made after RAIL_REFRESH_RETRY_HOURS (default 6).
Only one process runs a refresh at a time (file lock), so it is safe under gunicorn with several workers.

Settings (environment): RAIL_REFRESH_DAYS, RAIL_REFRESH_RETRY_HOURS, RAIL_OVERPASS (comma-separated list of
Overpass servers, tried in order), RAIL_REFRESH_START_DELAY (seconds before the first check, default 60).
"""
import fcntl
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
STATE_PATH = os.path.join(DATA, "refresh_state.json")
LOCK_PATH = os.path.join(DATA, "refresh.lock")
LOG_PATH = os.path.join(DATA, "refresh.log")
OSM_FILE = os.path.join(DATA, "raw", "osm_rail.json.gz")
DEFAULT_SERVERS = "https://overpass-api.de/api/interpreter,https://overpass.openstreetmap.fr/api/interpreter"


def _float_env(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return float(default)


def settings():
    return {"days": _float_env("RAIL_REFRESH_DAYS", 30), "retry_hours": _float_env("RAIL_REFRESH_RETRY_HOURS", 6),
            "servers": [u.strip() for u in os.environ.get("RAIL_OVERPASS", DEFAULT_SERVERS).split(",") if u.strip()],
            "delay": _float_env("RAIL_REFRESH_START_DELAY", 60)}


def read_state():
    try:
        with open(STATE_PATH) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_state(**changes):
    st = read_state()
    st.update(changes)
    os.makedirs(DATA, exist_ok=True)
    with open(STATE_PATH + ".tmp", "w") as f:
        json.dump(st, f)
    os.replace(STATE_PATH + ".tmp", STATE_PATH)


def next_due(cfg=None):
    """Unix time of the next refresh, or None when refreshing is off."""
    cfg = cfg or settings()
    if cfg["days"] <= 0:
        return None
    st = read_state()
    ok, tried = st.get("last_success"), st.get("last_attempt")
    if ok is None and os.path.exists(OSM_FILE):  # first start with an existing track file: count it as fresh
        ok = os.path.getmtime(OSM_FILE)
    due = (ok + cfg["days"] * 86400) if ok else 0
    if st.get("last_error") and tried:  # last attempt failed: retry sooner than the normal interval
        due = min(due, tried + cfg["retry_hours"] * 3600)
    return due


def _run(cmd, log):
    log.write(f"\n$ {' '.join(cmd)}\n")
    log.flush()
    return subprocess.run(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT).returncode


def _check_new_db(path, live_path):
    """The new database must look complete: same tables, plausible size, not much smaller than the live one."""
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        if con.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            return "integrity check failed"
        n = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("trains", "stations", "stops", "states")}
        if n["trains"] < 1000 or n["stations"] < 1000 or n["stops"] < 10000 or n["states"] < 1:
            return f"too little data: {n}"
        if os.path.exists(live_path):
            old = sqlite3.connect(f"file:{live_path}?mode=ro", uri=True)
            try:
                if n["trains"] < old.execute("SELECT COUNT(*) FROM trains").fetchone()[0] * 0.9:
                    return "fewer trains than the live database"
            finally:
                old.close()
    finally:
        con.close()
    return None


def refresh_now(db_path):
    """Run one full refresh. Returns (ok, message). Does nothing if another process is already refreshing."""
    os.makedirs(DATA, exist_ok=True)
    lock = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False, "another refresh is already running"
    cfg, new_path = settings(), db_path + ".new"
    write_state(last_attempt=time.time(), running=True, pid=os.getpid())
    try:
        with open(LOG_PATH, "w") as log:
            fetched = False
            for url in cfg["servers"]:
                # tiles cached for less than the refresh interval are reused, so a stopped run continues where it ended
                if _run([sys.executable, "scripts/fetch_osm_rail.py", "--overpass", url,
                         "--cache-max-age-days", str(max(cfg["days"] - 1, 1))], log) == 0:
                    fetched = True
                    break
            if not fetched:
                raise RuntimeError("could not download the track data from any Overpass server")
            if _run([sys.executable, "scripts/build_db.py", "--out", new_path], log) != 0:
                raise RuntimeError("building the new database failed")
        problem = _check_new_db(new_path, db_path)
        if problem:
            raise RuntimeError("new database rejected: " + problem)
        prev = db_path + ".prev"
        if os.path.exists(db_path):  # keep the old database as a backup, then swap; the live path is never missing
            if os.path.exists(prev):
                os.remove(prev)
            os.link(db_path, prev)
        os.replace(new_path, db_path)
        write_state(last_success=time.time(), last_error=None, running=False)
        return True, "database refreshed"
    except Exception as e:  # noqa: BLE001 - any failure leaves the live database untouched
        write_state(last_error=str(e), running=False)
        return False, str(e)
    finally:
        if os.path.exists(new_path):
            os.remove(new_path)
        st = read_state()
        if st.get("running") and st.get("pid") == os.getpid():
            write_state(running=False)
        lock.close()


def _loop(db_path):
    time.sleep(settings()["delay"])
    while True:
        cfg = settings()
        due = next_due(cfg)
        if due is not None and time.time() >= due and os.path.exists(db_path):
            refresh_now(db_path)
        time.sleep(3600)


_started = False


def start(db_path):
    """Start the background thread once per process (no-op when RAIL_REFRESH_DAYS=0)."""
    global _started
    if _started or settings()["days"] <= 0:
        return
    _started = True
    threading.Thread(target=_loop, args=(db_path,), daemon=True, name="rail-refresh").start()


def status():
    cfg, st = settings(), read_state()
    due = next_due(cfg)
    running = bool(st.get("running"))
    if running:
        try:
            os.kill(st.get("pid", 0), 0)
        except (OSError, TypeError):
            running = False
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t)) if t else None  # noqa: E731
    return {"enabled": cfg["days"] > 0, "interval_days": cfg["days"], "running": running,
            "last_success": iso(st.get("last_success")), "last_attempt": iso(st.get("last_attempt")),
            "last_error": st.get("last_error"), "next_due": iso(due) if due is not None else None}
