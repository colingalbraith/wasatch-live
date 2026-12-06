"""UDOT Traffic API (free developer key from udottraffic.utah.gov/developers).

Rate limit: 10 calls / 60 s. We make 2 calls per run.
"""
import collections
import hashlib
import os
import re
from concurrent.futures import ThreadPoolExecutor

import requests

from .common import haversine_km, http_get

BASE = "https://www.udottraffic.utah.gov/api"


def _key():
    return os.environ.get("UDOT_KEY")


def road_conditions():
    if not _key():
        return None
    return http_get(f"{BASE}/v3/get/roadconditions", params={"key": _key(), "format": "json"})


def cameras():
    if not _key():
        return None
    return http_get(f"{BASE}/v2/get/cameras", params={"key": _key(), "format": "json"})


def routes(names):
    """Route ids ("SR-190", "I-80", "US-40") named in segment names."""
    out = set()
    for n in names:
        for m in re.finditer(r"\b(SR|US|I)[- ](\d+)", n):
            out.add(f"{m.group(1)}-{m.group(2)}")
    return out


def match_road(conditions, keywords):
    """Worst restriction among the road-condition segments named in keywords."""
    kw = [k.lower() for k in keywords]
    hits = [c for c in conditions or [] if any(k in (c.get("RoadwayName") or "").lower() for k in kw)]
    if not hits:
        return None
    # worst restriction wins
    def severity(c):
        r = (c.get("Restriction") or "").lower()
        if "closed" in r:
            return 3
        if "chain" in r or "traction" in r:
            return 2
        if r and r != "none":
            return 1
        return 0
    # worst wins; on a tie, the segment listed last (nearest the resort)
    def order(c):
        n = (c.get("RoadwayName") or "").lower()
        return max((i for i, k in enumerate(kw) if k in n), default=-1)
    worst = max(hits, key=lambda c: (severity(c), order(c)))
    return {
        "segment": worst.get("RoadwayName"),
        "road": worst.get("RoadCondition"),
        "weather": worst.get("WeatherCondition"),
        "restriction": worst.get("Restriction"),
        "severity": severity(worst),
        "updated": worst.get("LastUpdated"),
    }


def cams_near(cams, lat, lon, km=12, limit=4, on_routes=None):
    """Closest enabled UDOT cams; with on_routes, only cams whose location names one of them."""
    near = []
    for c in cams or []:
        if c.get("Latitude") is None:
            continue
        if on_routes and not (routes([c.get("Location") or ""]) & on_routes):
            continue
        d = haversine_km(lat, lon, c["Latitude"], c["Longitude"])
        if d <= km:
            for v in c.get("Views") or []:
                if (v.get("Status") or "").lower() == "enabled":
                    near.append({"label": c.get("Location"), "image": v.get("Url"),
                                 "source": "UDOT", "km": round(d, 1)})
    near.sort(key=lambda x: x["km"])
    return near[:limit]


# UDOT serves a stock "camera offline" / logo image for dead cameras.
PLACEHOLDERS = {"0e8aaf5e8a", "585afd074b"}


def _fingerprint(url):
    try:
        b = requests.get(url, timeout=15).content
        return hashlib.md5(b).hexdigest()[:10] if len(b) > 2000 else None
    except Exception:  # noqa: BLE001
        return None


def drop_offline(per_resort, keep=4):
    """per_resort: {resort_id: [cam, ...]} -> same, minus cams showing UDOT's offline
    placeholder (known fingerprints, or any image shared by 2+ cams), capped at keep."""
    urls = sorted({c["image"] for cams in per_resort.values() for c in cams})
    with ThreadPoolExecutor(8) as ex:
        fp = dict(zip(urls, ex.map(_fingerprint, urls)))
    dup = {h for h, n in collections.Counter(v for v in fp.values() if v).items() if n > 1}
    bad = PLACEHOLDERS | dup
    return {rid: [c for c in cams if fp.get(c["image"]) and fp[c["image"]] not in bad][:keep]
            for rid, cams in per_resort.items()}
