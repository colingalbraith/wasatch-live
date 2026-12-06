"""Build site/data/terrain.u16 + terrain.json from AWS Terrain Tiles (USGS 3DEP in the US).

Default bbox covers all 9 resorts (Ogden Valley to Sundance). The shipped file
covers only the central Wasatch (SLC to Park City); run this once to widen it:

    python tools/build_heightmap.py                      # wide Wasatch, zoom 11
    python tools/build_heightmap.py --zoom 12 --width 1600

Output format matches what site/terrain.js reads: regular lon/lat grid,
uint16 little-endian, elevation = value * 0.1 + offset (metres), rows north to south.
"""
import argparse
import io
import json
import math
import pathlib
import sys

import numpy as np
import requests
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent
URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"


def lon2x(lon, z): return (lon + 180) / 360 * 2 ** z
def lat2y(lat, z):
    r = math.radians(lat)
    return (1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2 * 2 ** z


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--west", type=float, default=-111.98)
    ap.add_argument("--east", type=float, default=-111.36)
    ap.add_argument("--south", type=float, default=40.33)
    ap.add_argument("--north", type=float, default=41.45)
    ap.add_argument("--zoom", type=int, default=11)
    ap.add_argument("--width", type=int, default=1100, help="output columns; rows follow the aspect ratio")
    a = ap.parse_args()

    z = a.zoom
    x0, x1 = int(lon2x(a.west, z)), int(lon2x(a.east, z))
    y0, y1 = int(lat2y(a.north, z)), int(lat2y(a.south, z))
    n = (x1 - x0 + 1) * (y1 - y0 + 1)
    print(f"zoom {z}: {n} tiles")
    T = 256
    mosaic = np.zeros(((y1 - y0 + 1) * T, (x1 - x0 + 1) * T), dtype=np.float32)
    s = requests.Session()
    s.headers["User-Agent"] = "wasatch-live-heightmap/0.1"
    for ty in range(y0, y1 + 1):
        for tx in range(x0, x1 + 1):
            r = s.get(URL.format(z=z, x=tx, y=ty), timeout=30)
            r.raise_for_status()
            px = np.asarray(Image.open(io.BytesIO(r.content)).convert("RGB"), dtype=np.float32)
            mosaic[(ty - y0) * T:(ty - y0 + 1) * T, (tx - x0) * T:(tx - x0 + 1) * T] = \
                px[..., 0] * 256 + px[..., 1] + px[..., 2] / 256 - 32768
            print(".", end="", flush=True)
    print()

    # resample to a regular lon/lat grid (bilinear)
    kmx = 111.32 * math.cos(math.radians((a.south + a.north) / 2)) * (a.east - a.west)
    kmy = 111.0 * (a.north - a.south)
    W = a.width
    H = max(2, round(W * kmy / kmx))
    lons = np.linspace(a.west, a.east, W)
    lats = np.linspace(a.north, a.south, H)                      # north -> south
    fx = (np.array([lon2x(l, z) for l in lons]) - x0) * T
    fy = (np.array([lat2y(l, z) for l in lats]) - y0) * T
    FX, FY = np.meshgrid(fx, fy)
    ix, iy = np.clip(np.floor(FX).astype(int), 0, mosaic.shape[1] - 2), np.clip(np.floor(FY).astype(int), 0, mosaic.shape[0] - 2)
    dx, dy = FX - ix, FY - iy
    e = (mosaic[iy, ix] * (1 - dx) * (1 - dy) + mosaic[iy, ix + 1] * dx * (1 - dy)
         + mosaic[iy + 1, ix] * (1 - dx) * dy + mosaic[iy + 1, ix + 1] * dx * dy)

    offset = math.floor(float(e.min()))
    q = np.clip(np.round((e - offset) / 0.1), 0, 65535).astype("<u2")
    out = ROOT / "site" / "data"
    out.mkdir(parents=True, exist_ok=True)
    q.tofile(out / "terrain.u16")
    meta = {
        "name": "wasatch", "width": W, "height": H,
        "bounds": {"west": a.west, "south": a.south, "east": a.east, "north": a.north},
        "minElevation": round(float(e.min()), 1), "maxElevation": round(float(e.max()), 1),
        "encoding": {"file": "terrain.u16", "type": "uint16-le", "offset": float(offset), "scale": 0.1, "rowOrder": "north-to-south"},
        "synthetic": False,
        "source": {
            "name": "Terrain Tiles (Mapzen / Tilezen Joerd), Terrarium encoding",
            "url": "https://registry.opendata.aws/terrain-tiles/",
            "attribution": "Elevation: Terrain Tiles by Mapzen, hosted by AWS Open Data. United States 3DEP (formerly NED) terrain data courtesy of the U.S. Geological Survey.",
            "zoom": z, "tiles": n,
        },
    }
    (out / "terrain.json").write_text(json.dumps(meta, indent=2))
    print(f"wrote {W}x{H} grid, {meta['minElevation']}-{meta['maxElevation']} m -> {out}")


if __name__ == "__main__":
    sys.exit(main())
