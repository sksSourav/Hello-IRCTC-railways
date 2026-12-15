#!/usr/bin/env python3
"""Build the website as plain files that need no server.

    python scripts/build_db.py          # first, so data/railways.db exists
    python scripts/build_static.py      # writes dist/

dist/index.html + dist/data/*.js     for GitHub Pages or any static host; also opens from disk (double-click)
dist/hello-irctc-railways.html         ONE self-contained file (data and font inside), works offline

Test locally:  python -m http.server 8080 --directory dist     (then open http://localhost:8080)
or just double-click dist/hello-irctc-railways.html
"""
import argparse
import base64
import json
import os
import shutil
import sys

os.environ["RAIL_REFRESH_DAYS"] = "0"  # never start the background refresh from this script
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from app.server import app, DB_PATH, STATIC  # noqa: E402

NAMES = ("states", "stations", "trains", "shapes")


def js_safe(text):
    """JSON text that can sit inside a <script> element."""
    return text.replace("</", "<\\/").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(ROOT, "dist"))
    out = ap.parse_args().out
    if not os.path.exists(DB_PATH):
        sys.exit("data/railways.db is missing. Run: python scripts/build_db.py")

    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(os.path.join(out, "data"))
    client, data = app.test_client(), {}
    for n in NAMES:
        r = client.get(f"/api/bundle/{n}.json")
        assert r.status_code == 200, n
        data[n] = r.get_data(as_text=True)
        with open(os.path.join(out, "data", f"{n}.json"), "w", encoding="utf-8") as f:
            f.write(data[n])
        # the same data as a script: <script src> works when index.html is opened from disk (file://), fetch() does not
        with open(os.path.join(out, "data", f"{n}.js"), "w", encoding="utf-8") as f:
            f.write(f'(window.RAIL_INLINE=window.RAIL_INLINE||{{}}).{n}=' + js_safe(data[n]) + ";")

    # OpenStreetMap-derived files are offered under the ODbL, as the server does
    if json.loads(data["shapes"]):
        for url, name in (("/api/download/osm-tracks.geojson", "osm-tracks.geojson"), ("/api/download/osm_rail.json.gz", "osm_rail.json.gz")):
            r = client.get(url)
            if r.status_code == 200:
                with open(os.path.join(out, "data", name), "wb") as f:
                    f.write(r.get_data())
    shutil.copy(os.path.join(ROOT, "DATA_LICENSES.md"), os.path.join(out, "DATA_LICENSES.md"))

    page = open(os.path.join(STATIC, "index.html"), encoding="utf-8").read()
    marker = "<script>/*RAIL_CONFIG*/</script>"
    assert marker in page

    # 1) static site: page + data files + font
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(page.replace(marker, '<script>window.RAIL_DATA="data/";window.RAIL_SCRIPTS=1</script>'))
    shutil.copytree(os.path.join(STATIC, "fonts"), os.path.join(out, "fonts"))
    open(os.path.join(out, ".nojekyll"), "w").close()  # GitHub Pages: serve files as they are

    # 2) one offline file: data and font inside the page
    font = base64.b64encode(open(os.path.join(STATIC, "fonts", "Figtree-Variable.woff2"), "rb").read()).decode()
    single = page.replace("url(fonts/Figtree-Variable.woff2)", f"url(data:font/woff2;base64,{font})")
    inline = "window.RAIL_INLINE={" + ",".join(f'"{n}":{js_safe(data[n])}' for n in NAMES) + "}"
    single = single.replace(marker, "<script>" + inline + "</script>")
    path = os.path.join(out, "hello-irctc-railways.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(single)

    mb = lambda p: os.path.getsize(p) / 1e6  # noqa: E731
    print(f"wrote {out}/")
    for n in NAMES:
        print(f"  data/{n}.json  {mb(os.path.join(out, 'data', n + '.json')):.1f} MB")
    print(f"  hello-irctc-railways.html (single offline file)  {mb(path):.1f} MB")


if __name__ == "__main__":
    main()
