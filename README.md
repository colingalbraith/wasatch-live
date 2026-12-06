# Wasatch Live (working name)

Live call for every Salt Lake resort: snow, parking, canyon roads, webcams → one verdict
("Powder: go early", "Go now: full in ~35 min", "Reservations sold out", …).

```
resorts.yaml              resorts, pages, parking rules, road keywords, lot cams
collector/
  weather.py              NWS forecast + 24/72h snowfall (api.weather.gov, free)
  snotel.py               nearest SNOTEL station: depth, 24h change (USDA AWDB, free)
  udot.py                 canyon road restrictions + traffic cams (UDOT API, free key)
  resort_pages.py         headless-browser read of resort status/parking pages
                          (regex + optional LLM, LLM only when page text changes)
  parking_vision.py       YOLO car count inside lot polygon → fill %, minutes to full
  verdict.py              signals → one call
  collect.py              one run → data/latest.json + site/data/latest.json
  discover.py             finds webcam image URLs + JSON feeds per resort page
site/                     static site: index.html, app.js, charts.js, terrain.js (Three.js
                          point-cloud + ridgelines from AWS Terrain Tiles), calibrate.html
tools/make_sample.py      demo data (site shows a "Demo data" banner)
tests/                    pytest
```

## Run it (Mac or the 3080 desktop)

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env            # add UDOT_KEY (free) — optional ANTHROPIC_API_KEY
pytest -q                       # 7 tests
python -m collector.discover    # once: check pages, find cams, screenshots → data/discovery/
python -m collector.collect     # one run → site/data/latest.json
python -m http.server -d site 8000   # open http://localhost:8000
```

`python -m collector.collect --no-pages --no-vision` runs only the free government APIs
(fastest sanity check).

## 3D terrain

The point cloud is real USGS 3DEP elevation (via AWS Terrain Tiles), baked into
`site/data/terrain.u16` + `terrain.json`. The shipped file is the central Wasatch
(SLC to Park City, ~31 m cells, prepared by github.com/davezagin-max/ridgeline, MIT).
Widen it to cover Ogden Valley and Sundance too (needs internet, ~1 min):

```bash
python tools/build_heightmap.py          # writes site/data/terrain.*
```

## Parking-lot counting

1. Pick a lot webcam from `data/discovery/report.json` (`webcam_candidates`).
2. Open `site/calibrate.html`, load the frame, click the lot corners, enter capacity.
3. Paste the snippet into `lot_cams` in `resorts.yaml`.
4. Test one frame: `python -m collector.parking_vision some_frame.jpg`.
Capacity: count cars on a frame from a known-full morning. Fill-time needs ~30 min of
history (3+ readings) before "full in ~N min" appears.

## Deploy (free, GitHub only)

`.github/workflows/collect.yml` runs the collector on GitHub Actions every 10 minutes
and publishes `site/` to GitHub Pages. Free for a public repo.

- Secrets: `UDOT_KEY` (required for roads, cams, drive times), `ANTHROPIC_API_KEY` (optional).
- Variables: `ALERTS` (`on` / `dry`), `SITE_URL`, `NTFY_PREFIX`, `VISION` (`off` to skip car counting).
- History and alert state are kept on the `state` branch between runs.
- Run by hand: Actions tab, "collect", Run workflow. Locally: `./run.sh once`.

## Etiquette / legal

- Poll each page at most every 10 min, identify the crawler (`COLLECTOR_UA`).
- Webcam images: hot-link/link to the source, never re-host; show only our numbers
  (the annotated lot frames are our own boxes on a resort livestream frame, credited and linked).
- If a resort asks, remove it.

## Known gaps

- Resort page URLs in resorts.yaml are best guesses for a few resorts; `discover` flags any
  that fail. Lift-count regexes are generic; set `ANTHROPIC_API_KEY` for reliable
  extraction (~a few $/month since it only runs on changed pages).
- SNOTEL "new snow" is depth change at the nearest station (undercounts during settling).
- The YOLO detector itself was not run in the build sandbox; check counts on ~50 real
  frames first.
