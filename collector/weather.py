"""National Weather Service forecast (api.weather.gov, free, no key)."""
import datetime as dt
import re

from .common import http_get, mm_to_in

_DUR = re.compile(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?)?")


def _parse_valid_time(s):
    """'2026-12-05T18:00:00+00:00/PT6H' -> (start datetime, hours)."""
    start, dur = s.split("/")
    m = _DUR.fullmatch(dur)
    days, hours = (int(m.group(1) or 0), int(m.group(2) or 0)) if m else (0, 1)
    return dt.datetime.fromisoformat(start), days * 24 + hours


def snowfall_totals(grid_props, now=None, windows=(24, 72)):
    """Sum NWS gridpoint snowfallAmount (mm) over the next N hours.

    Periods straddling `now` or a window end are prorated by overlap.
    """
    now = now or dt.datetime.now(dt.timezone.utc)
    vals = (grid_props.get("snowfallAmount") or {}).get("values") or []
    out = {}
    for w in windows:
        end = now + dt.timedelta(hours=w)
        total = 0.0
        for v in vals:
            if v.get("value") is None:
                continue
            start, hours = _parse_valid_time(v["validTime"])
            if hours <= 0:
                continue
            stop = start + dt.timedelta(hours=hours)
            overlap = (min(stop, end) - max(start, now)).total_seconds() / 3600
            if overlap > 0:
                total += v["value"] * overlap / hours
        out[f"next_{w}h_in"] = mm_to_in(total)
    return out


def snow_timeline(grid_props, now=None, hours=72, step=6):
    """Bucket NWS snowfallAmount into `step`-hour blocks from now -> list of
    {"start": iso, "in": inches}. Periods are prorated across block edges."""
    now = (now or dt.datetime.now(dt.timezone.utc)).replace(minute=0, second=0, microsecond=0)
    now -= dt.timedelta(hours=now.hour % step)
    blocks = [now + dt.timedelta(hours=step * i) for i in range(hours // step)]
    totals = [0.0] * len(blocks)
    for v in (grid_props.get("snowfallAmount") or {}).get("values") or []:
        if v.get("value") is None:
            continue
        start, h = _parse_valid_time(v["validTime"])
        if h <= 0:
            continue
        stop = start + dt.timedelta(hours=h)
        for i, b in enumerate(blocks):
            e = b + dt.timedelta(hours=step)
            ov = (min(stop, e) - max(start, b)).total_seconds() / 3600
            if ov > 0:
                totals[i] += v["value"] * ov / h
    return [{"start": b.isoformat(), "in": mm_to_in(t)} for b, t in zip(blocks, totals)]


def forecast(lat, lon):
    pts = http_get(f"https://api.weather.gov/points/{lat:.4f},{lon:.4f}")["properties"]
    periods = http_get(pts["forecast"])["properties"]["periods"]
    grid = http_get(pts["forecastGridData"])["properties"]
    first = periods[0] if periods else {}
    return {
        "short": first.get("shortForecast"),
        "period": first.get("name"),
        "temp_f": first.get("temperature"),
        "wind": " ".join(x for x in [first.get("windSpeed"), first.get("windDirection")] if x),
        "periods": [
            {"name": p["name"], "short": p["shortForecast"], "temp_f": p["temperature"]}
            for p in periods[:4]
        ],
        **snowfall_totals(grid),
        "snow_timeline": snow_timeline(grid),
    }
