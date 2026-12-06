import json
import math
import os
import pathlib
import time

import requests
import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE = DATA / "cache"
SITE_DATA = ROOT / "site" / "data"

def _load_env(path=ROOT / ".env"):
    """Read KEY=value lines from .env (without overriding the real environment)."""
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.split(" #")[0].strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                if v.strip():
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()

UA = os.environ.get(
    "COLLECTOR_UA",
    "SLC-Ski-Conditions/0.1 (contact: colin.galbraith@utah.edu)",
)

_session = requests.Session()
_session.headers.update({"User-Agent": UA, "Accept": "application/json, */*"})


def http_get(url, params=None, timeout=20, retries=2, as_json=True):
    last = None
    for attempt in range(retries + 1):
        try:
            r = _session.get(url, params=params, timeout=timeout)
            r.raise_for_status()
            return r.json() if as_json else r
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise last


def load_config(path=None):
    with open(path or ROOT / "resorts.yaml") as f:
        return yaml.safe_load(f)


def haversine_km(lat1, lon1, lat2, lon2):
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def write_json(path, obj):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=2, default=str)
    tmp.replace(path)


def mm_to_in(mm):
    return None if mm is None else round(mm / 25.4, 1)
