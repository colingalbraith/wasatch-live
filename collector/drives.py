"""Canyon drives: live drive time from UDOT's overhead travel-time signs, road
weather along the drive from UDOT's road weather stations, and a rolling
history for the drive-time chart.

Configured under `drives:` in resorts.yaml. Two UDOT calls per run.
"""
import csv
import datetime as dt
import re

from .common import DATA, http_get
from . import udot

HISTORY = DATA / "history" / "drives.csv"
KEEP_DAYS = 28
WET = {"wet", "damp", "ice", "icy", "snow", "slush", "frost", "chemically wet"}


def signs():
    return http_get(f"{udot.BASE}/v2/get/messagesigns", params={"key": udot._key(), "format": "json"}) if udot._key() else None


def stations():
    return http_get(f"{udot.BASE}/v2/get/weatherstations", params={"key": udot._key(), "format": "json"}) if udot._key() else None


def minutes_after(text, keyword):
    """Minutes shown after `keyword` on a sign: '...COTTONWOOD CANYON TOP 26min' -> 26, '1hr 9min' -> 69."""
    t = " ".join(str(text).split()).upper()
    k = " ".join(keyword.split()).upper()
    i = t.find(k)
    if i < 0:
        return None
    m = re.match(r"[^0-9]*?(?:(\d+)\s*HR)?\s*(\d+)\s*MIN", t[i + len(k):])
    if not m:
        return None
    return int(m.group(1) or 0) * 60 + int(m.group(2))


def drive_time(sign_list, cfg_signs, now_ts):
    """First configured sign that currently shows a time for this drive."""
    by_name = {s.get("Name", ""): s for s in sign_list or []}
    for c in cfg_signs:
        s = next((v for k, v in by_name.items() if k.startswith(c["sign"])), None)
        if not s:
            continue
        age = now_ts - (s.get("LastUpdated") or 0)
        for msg in s.get("Messages") or []:
            mins = minutes_after(msg, c["match"])
            if mins is not None and 0 < mins < 300 and age < 3600:
                return {"minutes": mins, "from": c["from"], "sign": s.get("Name"), "updated": s.get("LastUpdated")}
    return None


def _num(v, lo, hi):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if lo <= x <= hi else None


def road_weather(station_list, names):
    """Readings from the named stations, in drive order, junk values dropped."""
    by_name = {s.get("StationName", ""): s for s in station_list or []}
    out = []
    for n in names:
        s = by_name.get(n)
        if not s:
            continue
        surf, air = _num(s.get("SurfaceTemp"), -30, 100), _num(s.get("AirTemperature"), -40, 90)
        status = (s.get("SurfaceStatus") or "").strip() or None
        if surf is None and air is None:
            continue
        ice = (status or "").lower() in ("ice", "icy", "snow", "slush", "frost") or (
            surf is not None and surf <= 32 and (status or "").lower() in WET)
        out.append({"name": n, "surface_f": surf, "air_f": air, "status": status, "ice": ice,
                    "gust_mph": _num(s.get("WindSpeedGust"), 0, 150)})
    return out


def summarize(wx):
    """One line of road weather for the whole drive."""
    if not wx:
        return None
    surf = [w for w in wx if w["surface_f"] is not None]
    cold = min(surf, key=lambda w: w["surface_f"]) if surf else None
    icy = [w for w in wx if w["ice"]]
    gust = max((w for w in wx if w["gust_mph"] is not None), key=lambda w: w["gust_mph"], default=None)
    if icy:
        risk = "ice"
    elif cold and cold["surface_f"] <= 34:
        risk = "freezing"
    else:
        risk = "clear"
    return {"risk": risk, "coldest": cold, "icy": [w["name"] for w in icy], "gust": gust,
            "stations": len(wx), "top": wx[-1]}


def _append(rows):
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    new = not HISTORY.exists()
    with HISTORY.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["t", "drive", "minutes"])
        w.writerows(rows)


def history(now):
    """{drive_id: [(datetime, minutes), ...]} for the last KEEP_DAYS days."""
    out = {}
    if not HISTORY.exists():
        return out
    cut = now - dt.timedelta(days=KEEP_DAYS)
    with HISTORY.open() as f:
        for row in csv.DictReader(f):
            t = dt.datetime.fromisoformat(row["t"])
            if t >= cut:
                out.setdefault(row["drive"], []).append((t, int(row["minutes"])))
    return out


def usual(points):
    """Free-flow time: the 10th percentile of what we've seen, once there's enough history."""
    vals = sorted(m for _, m in points)
    if len(vals) < 12:
        return None
    return vals[len(vals) // 10]


def collect(cfg_drives, resorts_out, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    sl, st = signs(), stations()
    by_id = {r["id"]: r for r in resorts_out}
    rows, out = [], []
    prev = history(now)
    for d in cfg_drives:
        time = drive_time(sl, d.get("signs") or [], now.timestamp()) if sl is not None else None
        last = (prev.get(d["id"]) or [(None, None)])[-1][0]
        if time and (last is None or (now - last).total_seconds() >= 300):  # one reading per run, not per retry
            rows.append([now.isoformat(timespec="seconds"), d["id"], time["minutes"]])
        wx = road_weather(st, d.get("stations") or []) if st is not None else []
        road = (by_id.get((d.get("resorts") or [None])[0]) or {}).get("road_status")
        out.append({"id": d["id"], "name": d["name"], "to": d.get("to", "the top"), "resorts": [by_id[i]["name"] for i in d.get("resorts", []) if i in by_id],
                    "time": time, "road_status": road, "weather": summarize(wx), "stations": wx})
    if rows:
        _append(rows)
    hist = history(now)
    for o in out:
        pts = hist.get(o["id"], [])
        o["usual"] = usual(pts)
        day0 = now - dt.timedelta(hours=18)
        o["history"] = [{"t": t.isoformat(), "min": m} for t, m in pts if t >= day0]
    return out
