# Raw data

Source files that `scripts/build_db.py` turns into `data/railways.db`. Licences and attribution: see [../../DATA_LICENSES.md](../../DATA_LICENSES.md).

| File | Contents | Licence |
|---|---|---|
| `Train_details_22122017.csv` | Indian Railways timetable, 22 Dec 2017: one row per stop (train no, name, sequence, station code and name, arrival, departure, distance, source and destination) | to be confirmed (supplied by project owner) |
| `stations_datameet.csv` | station code, name, state, zone, latitude, longitude | CC0 1.0 |
| `india_states.topo.json` | state and union territory borders (TopoJSON, `states` object) | none stated |
| `osm_rail.json.gz` | optional, created by `scripts/fetch_osm_rail.py`: OpenStreetMap `railway=rail` ways | ODbL 1.0, © OpenStreetMap contributors |
