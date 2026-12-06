"""USDA NRCS SNOTEL snowpack (AWDB REST API, free, no key).

Picks the nearest active Utah SNOTEL station to each resort and reports
current snow depth plus the 24h change (a proxy for new snow; settling makes
it an underestimate during storms, so the site labels it "measured nearby").
"""
from .common import CACHE, haversine_km, http_get, read_json, write_json

BASE = "https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1"
STATIONS_CACHE = CACHE / "snotel_ut_stations.json"


def ut_stations(refresh=False):
    cached = None if refresh else read_json(STATIONS_CACHE)
    if cached:
        return cached
    st = http_get(f"{BASE}/stations", params={
        "stationTriplets": "*:UT:SNTL", "activeOnly": "true",
    }, timeout=120)  # this endpoint takes ~60 s; cached after the first success
    slim = [
        {k: s.get(k) for k in ("stationTriplet", "name", "latitude", "longitude", "elevation")}
        for s in st
    ]
    write_json(STATIONS_CACHE, slim)
    return slim


def nearest_station(lat, lon, stations, max_km=20):
    best = min(
        (s for s in stations if s.get("latitude") is not None),
        key=lambda s: haversine_km(lat, lon, s["latitude"], s["longitude"]),
        default=None,
    )
    if best is None:
        return None
    d = haversine_km(lat, lon, best["latitude"], best["longitude"])
    return {**best, "distance_km": round(d, 1)} if d <= max_km else None


def summarize(series):
    """series: list of AWDB value dicts (hourly, oldest first) -> depth stats."""
    pts = [(v["date"], v["value"]) for v in series if v.get("value") is not None]
    if not pts:
        return {}
    now_date, now_val = pts[-1]
    out = {"depth_in": now_val, "as_of": now_date}
    if len(pts) > 1:
        # value closest to 24 h earlier (hourly data -> index -25 if present)
        ref = pts[-25] if len(pts) >= 25 else pts[0]
        out["change_24h_in"] = round(now_val - ref[1], 1)
    return out


def snowpack(lat, lon, stations=None):
    stations = stations or ut_stations()
    st = nearest_station(lat, lon, stations)
    if not st:
        return None
    resp = http_get(f"{BASE}/data", params={
        "stationTriplets": st["stationTriplet"],
        "elements": "SNWD,WTEQ",
        "duration": "HOURLY",
        "beginDate": "-30",
    }, timeout=60, retries=1)
    out = {"station": st["name"], "distance_km": st["distance_km"],
           "elevation_ft": st.get("elevation")}
    for block in (resp[0].get("data") if resp else []) or []:
        code = (block.get("stationElement") or {}).get("elementCode")
        stats = summarize(block.get("values") or [])
        if code == "SNWD":
            out.update(stats)
        elif code == "WTEQ" and stats:
            out["swe_in"] = stats.get("depth_in")
    try:
        daily = http_get(f"{BASE}/data", params={
            "stationTriplets": st["stationTriplet"], "elements": "SNWD",
            "duration": "DAILY", "beginDate": "-30",
        }, timeout=60, retries=1)
        vals = ((daily[0].get("data") or [{}])[0].get("values") or []) if daily else []
        out["depth_30d"] = [{"date": v["date"][:10], "in": v["value"]}
                            for v in vals if v.get("value") is not None]
    except Exception:  # noqa: BLE001  (trend is optional)
        pass
    return out
