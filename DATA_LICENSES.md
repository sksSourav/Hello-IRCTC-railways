# Data licences and attribution

This project combines several independent datasets. Each keeps its own licence. The project's database (`data/railways.db`) is a collection of these separate contents, and the licence of each part is listed below.

## OpenStreetMap railway tracks (ODbL 1.0)

Used for: drawing routes along the real tracks (optional; only when `data/raw/osm_rail.json.gz` is present).

> Contains information from OpenStreetMap (https://www.openstreetmap.org/copyright), which is made available here under the Open Database License (ODbL) 1.0 (https://opendatacommons.org/licenses/odbl/1-0/). © OpenStreetMap contributors.

Files and data covered by the ODbL in this project:

| Item | What it is |
|---|---|
| `data/raw/osm_rail.json.gz` | Extract of OpenStreetMap ways tagged `railway=rail` for India, simplified to about 10 m. A Derivative Database of OpenStreetMap. |
| `segments` table in `data/railways.db` (columns `shape`, `track_km`) | Track paths between consecutive stops, produced by matching stations to the OpenStreetMap tracks. A Derivative Database of OpenStreetMap. |
| `GET /api/bundle/shapes.json`, `GET /api/download/osm-tracks.geojson` | The same track paths as served by the website. |

How this project meets the ODbL:

1. **Attribution.** When track shapes are loaded, the map shows "Tracks © OpenStreetMap contributors" with a link to https://www.openstreetmap.org/copyright, and the "Data sources and licences" panel names the ODbL. API responses that contain OSM-derived data carry a `Link: <https://opendatacommons.org/licenses/odbl/1-0/>; rel="license"` header, and `/api/trains/<number>` includes a `path_attribution` notice.
2. **Share-alike.** The derived track data is offered to everyone under the ODbL 1.0, free of charge, in machine-readable form:
   - `GET /api/download/osm-tracks.geojson`: every matched track path, as GeoJSON with licence fields.
   - `GET /api/download/osm_rail.json.gz`: the OpenStreetMap track extract used for matching.
   - The same files are in this repository (`data/raw/osm_rail.json.gz`, and the build script that produces the rest).
3. **Keep the licence intact.** The OSM-derived files carry `license`, `license_url`, `attribution` and `notice` fields. Do not remove them, and do not add terms or technical measures (such as DRM) that restrict what the ODbL allows.
4. **Separate contents.** The timetable, station positions and state borders are independent datasets under their own licences (below). They are not licensed under the ODbL by being stored next to the track data.

If you change the matching (for example different thresholds) and publish the result, the changed track data is also a Derivative Database and must be offered under the ODbL in the same way. This is a summary, not legal advice; the licence text at https://opendatacommons.org/licenses/odbl/1-0/ is what applies.

## Indian Railways timetable

- File: `data/raw/Train_details_22122017.csv` (timetable as of 22 December 2017; 11,112 trains, about 186,000 stop rows)
- Used for: trains, stops, arrival and departure times, distances
- Source and licence: **supplied by the project owner; provenance and licence still to be confirmed.** The columns match the Indian Railways timetable releases on India's Open Government Data platform (https://www.data.gov.in/catalog/indian-railways-train-time-table), whose datasets are published under the Government Open Data License – India (GODL). If the file came from there, attribute it as "Source: Ministry of Railways, Government of India, via data.gov.in".

## Station coordinates (CC0 1.0)

- File: `data/raw/stations_datameet.csv` (8,990 stations, 8,697 with coordinates; gathered about 2016)
- Used for: station positions on the map
- Source: https://github.com/datameet/railways, by Sanjay Bhangar and Sajjad Anwar (DataMeet)
- Licence: CC0 1.0 (public domain dedication). Attribution is not required but is given here.
- Changes: 4 positions removed as inconsistent with track distances; 225 positions estimated by distance along the route (`stations.estimated = 1`).

## State and union territory borders

- File: `data/raw/india_states.topo.json`
- Used for: state borders on the map
- Source: https://github.com/udit-001/india-maps-data by udit-001
- Licence: **none stated by the author.** Without a licence, reuse rights are unclear. Ask the author for permission or a licence before using this commercially, or replace the file with boundaries under a clear licence.

## Live weather (Open-Meteo, CC BY 4.0)

The Wind, Temp and Humidity map layers use current conditions from the [Open-Meteo](https://open-meteo.com/) forecast API, licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The page fetches them in the visitor's browser only while a layer is on, and credits "Open-Meteo.com (CC BY 4.0)" next to the layer legend and in the page's Data sources list. Nothing is stored on the server. The free API is for non-commercial use; a commercial deployment needs an Open-Meteo API subscription.

## Figtree typeface (SIL OFL 1.1)

- Files: `app/static/fonts/Figtree-Variable.woff2`, licence in `app/static/fonts/OFL.txt`
- Source: https://github.com/erikdkennedy/figtree, Copyright 2022 The Figtree Project Authors
- Licence: SIL Open Font License 1.1. The font is served from this site, so visitors' browsers make no requests to Google Fonts or any other third party.

## Project code

The code in this repository (`app/`, `scripts/`, `tests/`, `deploy/`) has no licence file yet. Add a `LICENSE` file (for example MIT or Apache-2.0) before publishing if you want others to be able to reuse it. A code licence does not change the data licences above.
