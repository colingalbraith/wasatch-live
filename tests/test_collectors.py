import datetime as dt

from collector import parking_vision as pv
from collector import resort_pages, snotel, udot, weather
from collector.verdict import verdict

UTC = dt.timezone.utc


def test_snowfall_prorated():
    now = dt.datetime(2026, 12, 5, 18, tzinfo=UTC)
    grid = {"snowfallAmount": {"values": [
        {"validTime": "2026-12-05T12:00:00+00:00/PT12H", "value": 50.8},  # half overlaps -> 25.4mm
        {"validTime": "2026-12-06T06:00:00+00:00/PT6H", "value": 25.4},
        {"validTime": "2026-12-07T06:00:00+00:00/P1D", "value": 254.0},   # beyond 24h, inside 72h
    ]}}
    out = weather.snowfall_totals(grid, now=now)
    assert out["next_24h_in"] == 2.0
    assert out["next_72h_in"] == 12.0


def test_snow_timeline_blocks():
    now = dt.datetime(2026, 12, 5, 19, 30, tzinfo=UTC)          # floors to 18:00 block
    grid = {"snowfallAmount": {"values": [
        {"validTime": "2026-12-05T21:00:00+00:00/PT6H", "value": 25.4},  # 3h in block0, 3h in block1
    ]}}
    tl = weather.snow_timeline(grid, now=now)
    assert len(tl) == 12 and tl[0]["start"].startswith("2026-12-05T18:00")
    assert tl[0]["in"] == 0.5 and tl[1]["in"] == 0.5 and tl[2]["in"] == 0.0


def test_nearest_station():
    st = [{"stationTriplet": "1:UT:SNTL", "name": "Far", "latitude": 41.5, "longitude": -112.0},
          {"stationTriplet": "2:UT:SNTL", "name": "Near", "latitude": 40.59, "longitude": -111.64}]
    s = snotel.nearest_station(40.5884, -111.6386, st)
    assert s["name"] == "Near" and s["distance_km"] < 1
    assert snotel.nearest_station(37.0, -113.0, st) is None


def test_snotel_summary():
    vals = [{"date": f"h{i}", "value": 40 + (i >= 20) * 8} for i in range(30)]
    s = snotel.summarize(vals)
    assert s["depth_in"] == 48 and s["change_24h_in"] == 8


def test_udot_match_and_cams():
    conds = [{"RoadwayName": "SR-210 Little Cottonwood Canyon", "Restriction": "Traction Law",
              "RoadCondition": "Snow", "WeatherCondition": "Snowing"},
             {"RoadwayName": "I-15 Ogden", "Restriction": "none"}]
    m = udot.match_road(conds, ["SR-210"])
    assert m["severity"] == 2 and "Little" in m["segment"]
    cams = [{"Latitude": 40.57, "Longitude": -111.70, "Location": "LCC mouth",
             "Views": [{"Url": "u1", "Status": "Enabled"}]},
            {"Latitude": 37.0, "Longitude": -113.5, "Location": "St George",
             "Views": [{"Url": "u2", "Status": "Enabled"}]}]
    near = udot.cams_near(cams, 40.5884, -111.6386)
    assert [c["image"] for c in near] == ["u1"]


def test_page_heuristics():
    t = "Lifts 7 of 9 lifts open. Runs 85/116 runs. 24 hour: 11\" Base depth 64 in. Parking SOLD OUT for Saturday"
    f = resort_pages.heuristics(t)
    assert f["lifts_open"] == 7 and f["lifts_total"] == 9
    assert f["runs_open"] == 85 and f["new_snow_24h_in"] == 11 and f["base_in"] == 64
    assert f["parking_sold_out"]
    assert resort_pages.find_cams(["https://x/roundshot/a.jpg", "https://x/logo.svg"], []) == ["https://x/roundshot/a.jpg"]


def test_polygon_count_and_eta():
    poly = [[0, 0.5], [1, 0.5], [1, 1], [0, 1]]  # bottom half
    boxes = [(10, 60, 20, 80, 0.9, 2),   # car, bottom -> counted
             (10, 5, 20, 15, 0.9, 2),    # car, top -> not
             (40, 60, 50, 80, 0.9, 0),   # person -> not
             (60, 60, 70, 80, 0.1, 2)]   # low conf -> not
    assert pv.count_in_polygon(boxes, poly, 100, 100) == 1
    t0 = dt.datetime(2026, 12, 6, 15, tzinfo=UTC)
    pts = [(t0 + dt.timedelta(minutes=10 * i), 300 + 30 * i) for i in range(5)]  # +3 cars/min
    assert pv.eta_to_full(pts, 600) == 60   # 420 now, 180 left / 3 per min
    flat = [(t0 + dt.timedelta(minutes=10 * i), 300) for i in range(5)]
    assert pv.eta_to_full(flat, 600) is None


def test_verdicts():
    assert verdict({"road_status": {"severity": 3, "restriction": "Closed"}})["label"] == "Road closed"
    assert verdict({"facts": {"parking_sold_out": True}})["tone"] == "bad"
    v = verdict({"lots": [{"fill_pct": 80, "minutes_to_full": 25}]})
    assert v["label"].startswith("Go now")
    assert verdict({"snowpack": {"change_24h_in": 10}})["label"] == "Powder: go early"
    assert verdict({"weather": {"next_24h_in": 8}})["label"] == "Storm incoming"
    assert verdict({})["label"] == "Good to go"


def test_snow_cover_tracks_cars_against_open_snow():
    import numpy as np
    from collector import parking_vision as pv
    img = np.full((400, 800, 3), (235, 228, 222), np.uint8)       # bluish-white snow
    img[200:300, 0:400] = (40, 45, 60)                            # left half of zone: dark cars
    ref = [[0.6, 0.1], [0.9, 0.1], [0.9, 0.4], [0.6, 0.4]]        # open snow
    zone = [[0.0, 0.5], [1.0, 0.5], [1.0, 0.75], [0.0, 0.75]]
    cover, _, _ = pv.snow_cover(img, zone, ref)
    assert 0.4 < cover < 0.6
    empty, _, _ = pv.snow_cover(img, [[0.6, 0.0], [1.0, 0.0], [1.0, 0.45], [0.6, 0.45]], ref)
    assert empty < 0.05
