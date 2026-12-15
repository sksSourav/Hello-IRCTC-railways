"""Railway track graph built from OpenStreetMap ways, used to draw train routes along real tracks.

Pure standard library. Reads any of:
  * data/raw/osm_rail.json.gz           compact file written by scripts/fetch_osm_rail.py
  * Overpass API JSON                   (ways with "geometry", or ways + separate node elements)
  * GeoJSON LineString/MultiLineString  (e.g. HOT OSM export, osmium export); joined by shared coordinates

Main API:
  g = RailGraph.load(path)
  a = g.snap(lat, lon)             -> candidate positions on the track near a station
  r = g.route(a, b, limit_km)      -> (length_km, [lat, lon, lat, lon, ...]) or None
"""
import gzip
import heapq
import json
import math

# service tracks are kept (crossovers join parallel lines) but cost more to travel on
SERVICE_COST = {"crossover": 1.0, "siding": 2.5, "yard": 4.0, "spur": 4.0}
EXCLUDED_USAGE = {"industrial", "military", "test", "tourism"}
R_KM = 6371.0088
CELL = 0.05  # spatial index cell, degrees (~5 km)


def hav(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * R_KM * math.asin(min(1.0, math.sqrt(h)))


def keep_way(tags):
    if not tags:
        return True
    if tags.get("railway", "rail") != "rail":
        return False
    if tags.get("usage") in EXCLUDED_USAGE:
        return False
    return True


def cost_factor(tags):
    return SERVICE_COST.get((tags or {}).get("service"), 1.0)


def simplify(flat, tol_deg):
    """Douglas-Peucker on a flat [lat, lon, ...] list; keeps first and last point."""
    n = len(flat) // 2
    if n <= 2 or tol_deg <= 0:
        return list(flat)
    keep = [False] * n
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    t2 = tol_deg * tol_deg
    while stack:
        i, j = stack.pop()
        ax, ay, bx, by = flat[2 * i + 1], flat[2 * i], flat[2 * j + 1], flat[2 * j]
        dx, dy = bx - ax, by - ay
        L = dx * dx + dy * dy
        best, bi = -1.0, -1
        for k in range(i + 1, j):
            px, py = flat[2 * k + 1], flat[2 * k]
            if L == 0:
                d = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L))
                d = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
            if d > best:
                best, bi = d, k
        if best > t2:
            keep[bi] = True
            stack.append((i, bi))
            stack.append((bi, j))
    out = []
    for k in range(n):
        if keep[k]:
            out += (flat[2 * k], flat[2 * k + 1])
    return out


# ---------------------------------------------------------------- loading


def read_ways(path):
    """Yield ways as lists of (key, lat, lon). key is an OSM node id, or a coordinate key."""
    op = gzip.open if path.endswith(".gz") else open
    with op(path, "rt", encoding="utf-8") as f:
        data = json.load(f)

    if isinstance(data, dict) and data.get("format") == "india-rail-routes/osm-rail-1":
        for w in data["ways"]:
            ids, c = w["n"], w["c"]
            pts, lat, lon = [], 0, 0
            for k in range(len(ids)):
                lat += c[2 * k]
                lon += c[2 * k + 1]
                la, lo = lat / 1e6, lon / 1e6
                pts.append((ids[k] if ids[k] else ("c", lat, lon), la, lo))
            yield pts, w.get("f", 1.0)
        return

    if isinstance(data, dict) and "elements" in data:  # Overpass JSON
        nodes = {e["id"]: (e["lat"], e["lon"]) for e in data["elements"] if e["type"] == "node" and "lat" in e}
        for e in data["elements"]:
            if e["type"] != "way" or not keep_way(e.get("tags")):
                continue
            if "geometry" in e:
                pts = [(nid, g["lat"], g["lon"]) for nid, g in zip(e["nodes"], e["geometry"]) if g]
            else:
                pts = [(nid, *nodes[nid]) for nid in e["nodes"] if nid in nodes]
            if len(pts) >= 2:
                yield pts, cost_factor(e.get("tags"))
        return

    feats = data["features"] if isinstance(data, dict) and "features" in data else data
    for ft in feats:  # GeoJSON
        props = ft.get("properties") or {}
        if not keep_way(props):
            continue
        g = ft.get("geometry") or {}
        lines = [g["coordinates"]] if g.get("type") == "LineString" else g.get("coordinates", []) if g.get("type") == "MultiLineString" else []
        for line in lines:
            pts = [(("c", round(lat * 1e6), round(lon * 1e6)), lat, lon) for lon, lat, *_ in line]
            if len(pts) >= 2:
                yield pts, cost_factor(props)


class RailGraph:
    def __init__(self):
        self.node_xy = []   # node index -> (lat, lon)
        self.adj = []       # node index -> list of (edge index)
        self.edges = []     # (u, v, length_km, flat coords [lat, lon, ...], cumulative km per point, cost factor)
        self.grid = {}      # cell -> list of (edge, segment index)

    @classmethod
    def load(cls, *paths, simplify_deg=0.00015, gap_m=40):
        ways = [w for p in paths for w in read_ways(p)]
        deg = {}
        for w, _ in ways:
            for i, (k, _, _) in enumerate(w):
                deg[k] = deg.get(k, 0) + (1 if i in (0, len(w) - 1) else 2)
        g = cls()
        idx = {}

        def node(k, la, lo):
            i = idx.get(k)
            if i is None:
                i = idx[k] = len(g.node_xy)
                g.node_xy.append((la, lo))
                g.adj.append([])
            return i

        for w, f in ways:
            start = 0
            for i in range(1, len(w)):
                k = w[i][0]
                if i == len(w) - 1 or deg.get(k, 0) != 2:
                    seg = w[start:i + 1]
                    if len(seg) >= 2 and seg[0][0] != seg[-1][0] or len(seg) > 2:
                        g._add_edge(node(*seg[0]), node(*seg[-1]), seg, simplify_deg, f)
                    start = i
        g._bridge_gaps(gap_m / 1000)
        g._index()
        return g

    def _bridge_gaps(self, gap_km):
        """Join dead ends to any other track node closer than gap_km (small mapping gaps)."""
        cell = {}
        for i, (la, lo) in enumerate(self.node_xy):
            cell.setdefault((round(la * 200), round(lo * 200)), []).append(i)
        added = 0
        for i, (la, lo) in enumerate(self.node_xy):
            if len(self.adj[i]) != 1:
                continue
            own = {self.edges[e][0] for e in self.adj[i]} | {self.edges[e][1] for e in self.adj[i]}
            best = None
            cy, cx = round(la * 200), round(lo * 200)
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    for j in cell.get((cy + dy, cx + dx), ()):
                        if j in own:
                            continue
                        d = hav(la, lo, *self.node_xy[j])
                        if d <= gap_km and (best is None or d < best[0]):
                            best = (d, j)
            if best:
                j = best[1]
                self._add_edge(i, j, [(None, la, lo), (None, *self.node_xy[j])], 0, 1.0)
                added += 1
        self.bridged = added

    def _add_edge(self, u, v, seg, tol, factor=1.0):
        flat = []
        for _, la, lo in seg:
            flat += (la, lo)
        flat = simplify(flat, tol)
        cum = [0.0]
        for k in range(1, len(flat) // 2):
            cum.append(cum[-1] + hav(flat[2 * k - 2], flat[2 * k - 1], flat[2 * k], flat[2 * k + 1]))
        e = len(self.edges)
        self.edges.append((u, v, cum[-1], flat, cum, factor))
        self.adj[u].append(e)
        if v != u:
            self.adj[v].append(e)

    def _index(self):
        for e, edge in enumerate(self.edges):
            flat = edge[3]
            for k in range(len(flat) // 2 - 1):
                la1, lo1, la2, lo2 = flat[2 * k:2 * k + 4]
                for cy in range(math.floor(min(la1, la2) / CELL), math.floor(max(la1, la2) / CELL) + 1):
                    for cx in range(math.floor(min(lo1, lo2) / CELL), math.floor(max(lo1, lo2) / CELL) + 1):
                        self.grid.setdefault((cy, cx), []).append((e, k))

    @property
    def total_km(self):
        return sum(e[2] for e in self.edges)

    # ------------------------------------------------------------ snapping

    def snap(self, lat, lon, radius_km=3.0, max_edges=3):
        """Closest points on up to max_edges different track edges: list of (dist_km, edge, km_along_edge)."""
        kx = math.cos(math.radians(lat)) * 111.32
        ky = 110.57
        r = math.ceil(radius_km / (CELL * 100))
        cy0, cx0 = math.floor(lat / CELL), math.floor(lon / CELL)
        best = {}
        for cy in range(cy0 - r, cy0 + r + 1):
            for cx in range(cx0 - r, cx0 + r + 1):
                for e, k in self.grid.get((cy, cx), ()):
                    flat, cum = self.edges[e][3], self.edges[e][4]
                    ax, ay = (flat[2 * k + 1] - lon) * kx, (flat[2 * k] - lat) * ky
                    bx, by = (flat[2 * k + 3] - lon) * kx, (flat[2 * k + 2] - lat) * ky
                    dx, dy = bx - ax, by - ay
                    L = dx * dx + dy * dy
                    t = 0.0 if L == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L))
                    d = math.hypot(ax + t * dx, ay + t * dy)
                    if d <= radius_km and (e not in best or d < best[e][0]):
                        best[e] = (d, e, cum[k] + t * (cum[k + 1] - cum[k]))
        return sorted(best.values())[:max_edges]

    # ------------------------------------------------------------ geometry

    def cut(self, e, a_km, b_km):
        """Polyline of edge e between two distances along it (a > b walks backwards)."""
        flat, cum = self.edges[e][3], self.edges[e][4]
        rev = a_km > b_km
        lo, hi = (b_km, a_km) if rev else (a_km, b_km)

        def at(km):
            for k in range(1, len(cum)):
                if cum[k] >= km or k == len(cum) - 1:
                    s = cum[k] - cum[k - 1]
                    t = 0.0 if s == 0 else max(0.0, min(1.0, (km - cum[k - 1]) / s))
                    return [flat[2 * k - 2] + t * (flat[2 * k] - flat[2 * k - 2]), flat[2 * k - 1] + t * (flat[2 * k + 1] - flat[2 * k - 1])]
            return [flat[0], flat[1]]

        out = at(lo)
        for k in range(len(cum)):
            if lo < cum[k] < hi:
                out += (flat[2 * k], flat[2 * k + 1])
        out += at(hi)
        if rev:
            pts = [out[i:i + 2] for i in range(0, len(out), 2)][::-1]
            out = [c for p in pts for c in p]
        return out

    def _edge_from(self, e, node):
        """Full polyline of edge e starting at node."""
        u, v, length = self.edges[e][:3]
        return self.cut(e, 0.0, length) if node == u else self.cut(e, length, 0.0)

    # ------------------------------------------------------------ routing

    def route(self, A, B, limit_km, snap_penalty=2.0):
        """Shortest track path between two snapped stations, or None if none within limit_km."""
        if not A or not B:
            return None
        best = None
        # both on the same edge
        for da, ea, ta in A:
            for db, eb, tb in B:
                if ea == eb:
                    c = abs(ta - tb) * self.edges[ea][5] + (da + db) * snap_penalty
                    if best is None or c < best[0]:
                        best = (c, abs(ta - tb), self.cut(ea, ta, tb))
        # Dijkstra from the ends of A's edges to the ends of B's edges
        dist, prev, heap = {}, {}, []
        for i, (da, ea, ta) in enumerate(A):
            u, v, length, _, _, f = self.edges[ea]
            for n, c in ((u, ta), (v, length - ta)):
                c0 = c * f + da * snap_penalty
                if c0 < dist.get(n, 1e18):
                    dist[n] = c0
                    prev[n] = ("start", i)
                    heapq.heappush(heap, (c0, n))
        targets = {}
        for j, (db, eb, tb) in enumerate(B):
            u, v, length, _, _, f = self.edges[eb]
            targets.setdefault(u, []).append((tb * f + db * snap_penalty, j, eb, tb))
            targets.setdefault(v, []).append(((length - tb) * f + db * snap_penalty, j, eb, tb))
        best_end = None
        while heap:
            c, n = heapq.heappop(heap)
            if c > dist.get(n, 1e18):
                continue
            if c > limit_km * 1.6 + 5 or (best is not None and c >= best[0]) or (best_end and c >= best_end[0]):
                break
            for extra, j, eb, tb in targets.get(n, ()):
                tot = c + extra
                if best_end is None or tot < best_end[0]:
                    best_end = (tot, n, j, eb, tb)
            for e in self.adj[n]:
                u, v, length, _, _, f = self.edges[e]
                m = v if n == u else u
                nc = c + length * f
                if nc < dist.get(m, 1e18):
                    dist[m] = nc
                    prev[m] = ("edge", e, n)
                    heapq.heappush(heap, (nc, m))
        if best_end is not None and (best is None or best_end[0] < best[0]):
            tot, n, j, eb, tb = best_end
            # walk back to the start
            chain, m = [], n
            while prev[m][0] == "edge":
                _, e, p = prev[m]
                chain.append((e, p))
                m = p
            i = prev[m][1]
            da, ea, ta = A[i]
            u, v, length = self.edges[ea][:3]
            pts = self.cut(ea, ta, 0.0 if m == u else length)
            km = abs(ta - (0.0 if m == u else length))
            for e, p in reversed(chain):
                pts += self._edge_from(e, p)
                km += self.edges[e][2]
            u, v, length = self.edges[eb][:3]
            pts += self.cut(eb, 0.0 if n == u else length, tb)
            km += abs((0.0 if n == u else length) - tb)
            best = (tot, km, pts)
        if best is None or best[1] > limit_km:
            return None
        pts = best[2]
        clean = pts[:2]
        for k in range(2, len(pts), 2):
            if pts[k] != clean[-2] or pts[k + 1] != clean[-1]:
                clean += pts[k:k + 2]
        return best[1], clean
