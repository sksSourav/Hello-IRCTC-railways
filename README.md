# Hello-IRCTC-railways

Interactive map of the Indian Railways network: 11,112 trains and 8,148 stations on a map of India with state borders.

- **Train:** search a number or name to draw its route with every stop, arrival and departure time, day and distance.
- **Station:** list every train calling at a station, filter by trains that also call at another station.
- **Journey:** find trains between two stations, optionally including stations within 25–100 km.
- **Live running status:** with your own free [RailRadar](https://railradar.in/docs/quickstart) API key (pasted in the panel, kept in the browser), each train gets a live position, delay, speed and next stops, and each station a live board for the next 4 hours. Only sent when you tap a Live button.
- **Tickets and more (RailRadar):** PNR status with confirmation chance, seat availability (14-day calendar), fares with breakdown, coach layout, delay history, a station's current timetable, today's route and track for any train, live trains between two stations, today's cancellations and diversions, and the current train list (full names, trains newer than 2017). Every answer is saved on the device in IndexedDB ("Saved RailRadar data" in the panel: counts, download as JSON, delete); stations learnt this way fill in missing map positions and new stations.
- **Live weather:** animated surface wind, a temperature map and rain (blue streaks, mm/h, from current 15-minute precipitation) from [Open-Meteo](https://open-meteo.com/) (buttons at the bottom right; tap the map for the values there). Current conditions on a 2° grid, refreshed every 30 minutes and cached in the browser.
- Pin stations, train labels drawn along their lines when zoomed in, Balangir always shown.
- Routes follow the real railway tracks from OpenStreetMap once you add the track file (see [Real track shapes](#real-track-shapes-from-openstreetmap)); otherwise they are straight lines between stops.

The data lives in a SQLite database (`data/railways.db`) built from the raw files in `data/raw/`. A small Flask server serves the page and a JSON API. Data licences and attribution, including how the project complies with the OpenStreetMap ODbL, are in [DATA_LICENSES.md](DATA_LICENSES.md).

```
app/
  server.py                 Flask app: web page, JSON API, licence and download endpoints
  static/index.html         the map page (plain HTML/JS, canvas rendering, no build step)
  static/fonts/             Figtree font (self-hosted) and its licence
data/
  raw/                      source data (committed), see data/raw/README.md
  railways.db               built database (not committed)
  osm_cache/                Overpass download cache (not committed)
scripts/
  build_db.py               builds railways.db from data/raw
  fetch_osm_rail.py         downloads OpenStreetMap railway tracks to data/raw/osm_rail.json.gz
  rail_graph.py             track graph: snaps stations to tracks, finds the track path between stops
tests/                      API and track-graph tests
deploy/                     nginx and systemd examples
DATA_LICENSES.md            data sources, licences, ODbL compliance
Dockerfile, docker-compose.yml, .github/workflows/ci.yml
```

## Dependencies

### Software

| Dependency | Version | Needed for | Licence |
|---|---|---|---|
| Python | 3.10 or newer (tested on 3.13; CI and Docker use 3.12) | everything | PSF |
| Flask | 3.1.3 (pinned in `requirements.txt`) | web server and API | BSD-3-Clause |
| ↳ Werkzeug, Jinja2, MarkupSafe, itsdangerous, click, blinker | installed automatically with Flask (tested: 3.1.9, 3.1.6, 3.0.3, 2.2.0, 8.5.0, 1.9.0) | Flask internals | BSD-3-Clause / MIT |
| gunicorn | 23.0.0 (pinned) | production server (Linux/macOS; not used by `python -m app.server`) | MIT |
| SQLite | the version built into Python's `sqlite3` module | database | public domain |
| Python standard library | `argparse, collections, csv, gzip, hashlib, heapq, json, math, mimetypes, os, re, sqlite3, sys, time, urllib, unittest, tempfile, functools` | build scripts, track matching, tests | PSF |
| Docker + Docker Compose | Docker with the Compose v2 plugin (`docker compose`) | optional: container deployment | Apache-2.0 |
| Base image `python:3.12-slim` | pulled by the Dockerfile | optional: container deployment | various (Debian, PSF) |
| nginx, certbot | any current version | optional: domain name and HTTPS | BSD-2-Clause, Apache-2.0 |
| systemd | any | optional: running without Docker | LGPL |
| osmium-tool | 1.14+ | optional: making a track file from Geofabrik's `.osm.pbf` instead of using Overpass | GPL-3.0 |
| GitHub Actions `actions/checkout@v4`, `actions/setup-python@v5` | as in `ci.yml` | CI on GitHub | MIT |

No JavaScript build tools, npm packages or CDNs. The page is one HTML file with inline CSS and JavaScript, and the font is served by the app itself.

### Network services

| Service | Used when | Notes |
|---|---|---|
| Overpass API (`https://overpass-api.de/api/interpreter` by default) | only when you run `scripts/fetch_osm_rail.py` | public and free with fair-use limits; the script waits between requests and backs off when the server is busy. Use `--overpass` for another instance. |
| Open-Meteo forecast API (`https://api.open-meteo.com/v1/forecast`) | in visitors' browsers, only while a weather layer is on (Wind is on by default) | free, no key, CC BY 4.0, fair-use limit 10,000 calls a day; one refresh of the 306-point grid counts as 306 calls, so the page caches it for 30 minutes |
| RailRadar API (`https://api.railradar.in/v1`) | in visitors' browsers, only when they tap a Live button and have saved their own key | free key: 500 requests a month, 30 a minute |
| PyPI, Docker Hub, GitHub | installing, building and CI | |

Apart from the live weather layers, the website calls no outside services: visitors' browsers load everything else from your server. With every weather layer off, nothing is requested from anywhere else.

### Browser

The page needs a current browser: Chrome or Edge 123+, Firefox 120+, Safari 17.5+ (desktop and mobile). It uses Canvas 2D with `Path2D`, `fetch` with streamed responses, `ResizeObserver`, CSS `light-dark()` and `color-mix()`, and `localStorage` for pinned stations (optional: pins just aren't remembered without it).

### Data

| Dataset | File | Date | Licence | Required |
|---|---|---|---|---|
| Indian Railways timetable | `data/raw/Train_details_22122017.csv` (16.7 MB) | 22 Dec 2017 | to be confirmed, supplied by project owner (see DATA_LICENSES.md) | yes |
| Station coordinates, datameet/railways | `data/raw/stations_datameet.csv` (0.4 MB) | about 2016 | CC0 1.0 | yes |
| State borders, udit-001/india-maps-data | `data/raw/india_states.topo.json` (0.9 MB) | not stated (borders include Ladakh as a separate union territory, so after 2019) | none stated | yes |
| OpenStreetMap railway tracks | `data/raw/osm_rail.json.gz` (created by you) | date of download | ODbL 1.0, © OpenStreetMap contributors | no, but needed for routes along real tracks |
| Figtree typeface | `app/static/fonts/Figtree-Variable.woff2` | 2022 | SIL OFL 1.1 | yes (page font) |

Known data limits: the timetable has no days of the week and train names are cut short in it; times and routes may have changed since 2017; 287 small stations have no position, so they appear in lists but not on the map.

## Run locally

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python scripts/build_db.py           # about 2 seconds without track data, creates data/railways.db
python -m app.server                 # open http://localhost:8000
python -m unittest discover -s tests -v
```

## Real track shapes from OpenStreetMap

Without track data, routes are straight lines between stops. To draw them along the actual tracks:

```bash
python scripts/fetch_osm_rail.py      # downloads India's railway=rail tracks via the Overpass API
python scripts/build_db.py            # matches every stop-to-stop hop to the tracks
git add data/raw/osm_rail.json.gz && git commit -m "Add OpenStreetMap track data"
```

- The download goes tile by tile (2° × 2°, 139 tiles) and caches each tile in `data/osm_cache/`, so if it stops you can run it again and it continues. Expect 20–60 minutes, depending on how busy the public Overpass server is.
- If you already have OSM data, skip the download: `python scripts/fetch_osm_rail.py --from-file rail.geojson`. It accepts Overpass JSON or GeoJSON, such as a HOT OSM "railways lines" export from data.humdata.org, or an extract from Geofabrik's `india-latest.osm.pbf` made with osmium:
  ```bash
  osmium tags-filter india-latest.osm.pbf w/railway=rail -o rail.osm.pbf
  osmium export rail.osm.pbf -o rail.geojson
  ```
- Matching: each station is snapped to the nearest track within 2 km. For each pair of consecutive stops, the shortest path along the tracks is found (sidings and yards cost extra, crossovers join parallel lines, gaps under 40 m in the mapping are bridged). A path is kept only if its length is within 20% (+3 km) of the timetable distance; otherwise that hop stays a straight line. `GET /api/health` reports how many hops were matched.
- To refresh the tracks later, delete `data/osm_cache/` and run both scripts again.

### OpenStreetMap licence (ODbL)

OpenStreetMap data is © OpenStreetMap contributors and licensed under the [Open Database License 1.0](https://opendatacommons.org/licenses/odbl/1-0/). The project already does what the licence asks for (details in [DATA_LICENSES.md](DATA_LICENSES.md)):

- the map shows "Tracks © OpenStreetMap contributors" linked to https://www.openstreetmap.org/copyright whenever track shapes are loaded, and the "Data sources and licences" panel names the ODbL;
- the derived track data is free to download under the ODbL at `/api/download/osm-tracks.geojson` and `/api/download/osm_rail.json.gz`, and is in this repository;
- OSM-derived API responses carry a licence `Link` header, and the files carry licence and attribution fields.

Keep these in place if you change the site. If you change the matching and publish the result, offer the changed track data under the ODbL as well.

## Static website and single offline file (no server)

The page does all its work in the browser after loading four data files, so the whole site can be built as plain files:

```bash
python scripts/build_db.py
python scripts/build_static.py        # writes dist/
```

| Output | Use |
|---|---|
| `dist/index.html` + `dist/data/` + `dist/fonts/` | upload to GitHub Pages, Netlify, Cloudflare Pages or any static host. Data loads through script tags, so double-clicking `dist/index.html` works too |
| `dist/hello-irctc-railways.html` | **one self-contained file** (data and font inside, about 4 MB, more with track data). Works offline; copy it, email it, open it from disk |

**Test it**
```bash
python -m http.server 8080 --directory dist      # then open http://localhost:8080
```
For the single file, open `dist/hello-irctc-railways.html` in a browser (double-click). To prove it works offline, switch off Wi-Fi first and reload: nothing is requested from the network.
Check: the map and borders appear, search "12951" and see the route and stops, try the Station and Journey tabs, and switch Curved/Straight.

**GitHub Pages.** Once, in the repository: Settings > Pages > Build and deployment > Source: **GitHub Actions**. After that `.github/workflows/pages.yml` builds and publishes on every push to `main`, and monthly it re-downloads the OpenStreetMap tracks first. The site is at `https://<your-user>.github.io/Hello-IRCTC-railways/`. Run it by hand from the Actions tab (Run workflow, tick "Re-download OpenStreetMap tracks") to refresh the tracks now. To have track-following routes on Pages without waiting for that, commit `data/raw/osm_rail.json.gz` after downloading it.

The static site has no server, so the `/api/*` endpoints, the live database refresh and (later) live train data need the Flask server; the page itself does not use them.

## Automatic refresh of track data and database

The web server refreshes itself. Every `RAIL_REFRESH_DAYS` days (default 30) a background thread downloads the OpenStreetMap tracks tile by tile, builds a **new** database next to the live one (`data/railways.db.new`), checks it, and swaps it in atomically. The live database is never modified before the new one is complete, and the previous one is kept as `data/railways.db.prev`. If a download or build fails, or the new database looks incomplete (too few trains or stops), nothing changes and the refresh is retried after `RAIL_REFRESH_RETRY_HOURS` (default 6). Running pages pick up the new data without a restart.

| Setting | Default | Meaning |
|---|---|---|
| `RAIL_REFRESH_DAYS` | `30` | days between refreshes, `0` turns it off |
| `RAIL_REFRESH_RETRY_HOURS` | `6` | wait after a failed attempt |
| `RAIL_OVERPASS` | overpass-api.de, overpass.openstreetmap.fr | comma-separated Overpass servers, tried in order |
| `RAIL_REFRESH_START_DELAY` | `60` | seconds after start before the first check |

`GET /api/refresh` shows the last success, the last error and the next due time; the log of the last run is `data/refresh.log`. A refresh takes 20 to 60 minutes and runs in the background while the site stays up. With several gunicorn workers only one runs it (file lock). Containers lose `data/` when they are replaced, so on hosts with an ephemeral disk mount a persistent volume at `/srv/data` seeded with the built database, or rebuild the image regularly instead.

## Push to GitHub

Create an empty repository on GitHub (no README or licence), then:

```bash
git init
git add .
git commit -m "Hello-IRCTC-railways: map, API and database"
git branch -M main
git remote add origin https://github.com/sksSourav/Hello-IRCTC-railways.git
git push -u origin main
```

The CI workflow builds the database, runs the tests and builds the Docker image on every push. The code is MIT licensed (`LICENSE`). Before making the repository public, settle the open data questions in DATA_LICENSES.md (timetable provenance, state border licence).

## Deploy to a server

### Option A: Docker (recommended)

```bash
git clone https://github.com/sksSourav/Hello-IRCTC-railways.git
cd Hello-IRCTC-railways
docker compose up -d --build        # builds the database inside the image
curl http://localhost:8000/api/health
```

To update after a new push: `git pull && docker compose up -d --build`.

### Option B: without Docker

```bash
sudo git clone https://github.com/sksSourav/Hello-IRCTC-railways.git /opt/hello-irctc-railways
cd /opt/hello-irctc-railways
sudo python3 -m venv .venv && sudo .venv/bin/pip install -r requirements.txt
sudo .venv/bin/python scripts/build_db.py
sudo chown -R www-data /opt/hello-irctc-railways
sudo cp deploy/hello-irctc-railways.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now hello-irctc-railways
```

### Option C: hosted platforms (Render, Fly.io, Railway, Cloud Run)

The Dockerfile builds the database and listens on `$PORT`, so any container host works.
- **Render:** New > Blueprint, pick the repository (`render.yaml` is included).
- **Fly.io:** `fly launch --copy-config --no-deploy && fly deploy` (`fly.toml` is included).
- **Railway / Cloud Run:** deploy from the repository; the Dockerfile is detected.

GitHub Pages cannot host this site, because it needs the Flask server.

### Domain and HTTPS

Put nginx in front (`deploy/nginx.conf` is a ready example), then run `sudo certbot --nginx -d your.domain`. With Docker, change the port line in `docker-compose.yml` to `"127.0.0.1:8000:8000"` so only nginx can reach it.

Settings: `PORT` (default 8000, for `python -m app.server`) and `RAIL_DB` (path to the database, default `data/railways.db`).

## Database

| Table | Contents |
|---|---|
| `stations` | id, code, name, state, lat, lon (NULL if unknown), estimated (1 = position estimated along the route), train_count |
| `trains` | id, number, name, source_id, dest_id, stop_count, distance_km, duration_min |
| `stops` | train_id, seq, station_id, arrival_min, departure_min (minutes after midnight), day (1 = first day), distance_km |
| `segments` | a_id, b_id (consecutive stops, a_id < b_id), timetable_km, track_km, shape (track polyline from OSM, NULL if not matched; ODbL) |
| `states` | id, name, rings (JSON outline coordinates) |
| `meta` | sources, licences and build statistics |

Example query, every train between Puri and Surat:

```sql
SELECT t.number, t.name, a.departure_min, b.arrival_min
FROM stops a JOIN stops b ON b.train_id = a.train_id AND b.seq > a.seq
JOIN trains t ON t.id = a.train_id
WHERE a.station_id = (SELECT id FROM stations WHERE code='PURI')
  AND b.station_id = (SELECT id FROM stations WHERE code='ST');
```

To load new timetable data, replace the CSV in `data/raw/` (same columns), run `python scripts/build_db.py` again and restart the server (or rebuild the Docker image).

The build script cleans the data: it repairs 5 rows split by a line break, maps CSMT to the CSTM coordinates, drops 4 station positions that disagree with track distances, and estimates 225 missing positions from distance along the route.

## API

| Endpoint | Returns |
|---|---|
| `GET /api/health` | status and build statistics |
| `GET /api/licences` | data sources, licences and the OSM notice |
| `GET /api/stations?q=puri&limit=20` | station search by name or code |
| `GET /api/trains/12951` | a train with all stops, times and the path between each pair of stops |
| `GET /api/stations/ST/trains` | every train calling at a station |
| `GET /api/journey?from=PURI&to=ST&radius_km=50` | trains between two stations, including nearby stations |
| `GET /api/download/osm-tracks.geojson` | all matched track paths, ODbL (404 if no track data) |
| `GET /api/download/osm_rail.json.gz` | the OpenStreetMap track extract, ODbL (404 if no track data) |
| `GET /api/bundle/{stations,trains,states,shapes}.json` | compact files the map page loads (gzipped, cached with ETag) |
