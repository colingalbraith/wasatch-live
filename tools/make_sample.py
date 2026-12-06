"""Write site/data/sample.json: clearly-flagged placeholder data so the site
renders before the collector has run. The site shows a "Demo data" banner."""
import datetime as dt
import json
import math
import pathlib
import random
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from collector.common import SITE_DATA, load_config  # noqa: E402
from collector.verdict import verdict  # noqa: E402

random.seed(7)
cfg = load_config()
now = dt.datetime.now(dt.timezone.utc).replace(second=0, microsecond=0)
block0 = now.replace(minute=0) - dt.timedelta(hours=now.hour % 6)

# one storm arriving ~18-36h out, stronger in the Cottonwoods
STORM = {"Little Cottonwood": 1.0, "Big Cottonwood": 0.9, "Park City": 0.55,
         "Ogden Valley": 0.75, "Provo Canyon": 0.6}
NEW24 = {"alta": 9, "snowbird": 8, "brighton": 7, "solitude": 7, "parkcity": 3,
         "deervalley": 3, "snowbasin": 5, "powdermountain": 6, "sundance": 4}
BASE = {"alta": 58, "snowbird": 61, "brighton": 49, "solitude": 52, "parkcity": 34,
        "deervalley": 31, "snowbasin": 40, "powdermountain": 44, "sundance": 29}


def timeline(k):
    out = []
    for i in range(12):
        c = 4.5 * k * math.exp(-((i - 4.5) ** 2) / 3.2) + 0.4 * k * math.exp(-((i - 9) ** 2) / 1.5)
        out.append({"start": (block0 + dt.timedelta(hours=6 * i)).isoformat(), "in": round(c, 1)})
    return out


def depth30(base, new):
    days, d, out = 30, base - 22, []
    storms = {6: 9, 13: 6, 19: 12, 25: 5}
    for i in range(days):
        d += storms.get(i, 0) - (0.35 if d > 20 else 0)
        if i == days - 1:
            d = base
        out.append({"date": (now - dt.timedelta(days=days - 1 - i)).date().isoformat(), "in": round(d)})
    out[-2]["in"] = base - new + 2
    return out


def fill_curve(final_pct, minutes=110, step=10):
    pts = []
    for m in range(0, minutes + 1, step):
        x = m / minutes
        pct = final_pct * (0.18 + 0.82 * (1 / (1 + math.exp(-7 * (x - 0.55)))) / (1 / (1 + math.exp(-7 * 0.45))))
        pts.append({"t": (now - dt.timedelta(minutes=minutes - m)).isoformat(), "pct": min(100, round(pct))})
    return pts


LOTS = {"alta": ("Wildcat lot", 78, 35), "solitude": ("Moonbeam lot", 71, 48),
        "brighton": ("Main lot", 92, 12), "snowbird": ("Entry 2 lot", 54, None)}

out = []
for r in cfg["resorts"]:
    item = {k: r.get(k) for k in ("id", "name", "area", "road", "lat", "lon", "parking", "pages")}
    k = STORM[r["area"]]
    tl = timeline(k)
    item["weather"] = {"short": random.choice(["Snow showers", "Mostly cloudy", "Light snow"]),
                       "temp_f": random.randint(14, 26),
                       "next_24h_in": round(sum(b["in"] for b in tl[:4]), 1),
                       "next_72h_in": round(sum(b["in"] for b in tl), 1), "snow_timeline": tl}
    item["snowpack"] = {"station": "Demo station", "depth_in": BASE[r["id"]],
                        "change_24h_in": NEW24[r["id"]], "depth_30d": depth30(BASE[r["id"]], NEW24[r["id"]])}
    item["facts"] = {"lifts_open": random.randint(5, 10), "lifts_total": 10}
    if r["id"] == "brighton":
        item["facts"]["parking_sold_out"] = True
    lcc = r["road"] in ("SR-210", "SR-190")
    item["road_status"] = {"segment": r["road"], "road": "Snow covered" if lcc else "Wet",
                           "weather": "Snowing" if lcc else "Cloudy",
                           "restriction": "Traction Law" if lcc else "none", "severity": 2 if lcc else 0}
    if r["id"] in LOTS:
        name, pct, eta = LOTS[r["id"]]
        item["lots"] = [{"lot": name, "capacity": 600, "cars": round(6 * pct), "fill_pct": pct,
                         "minutes_to_full": eta, "history": fill_curve(pct)}]
    else:
        item["lots"] = []
    item["cams"], item["road_cams"] = [], []
    item["verdict"] = verdict(item)
    out.append(item)

doc = {"updated_at": now.isoformat(), "is_sample": True, "resorts": out, "errors": []}
SITE_DATA.mkdir(parents=True, exist_ok=True)
(SITE_DATA / "sample.json").write_text(json.dumps(doc, indent=2))
print("wrote", SITE_DATA / "sample.json")
for r in out:
    print(f"{r['id']:>15} {r['verdict']['label']:<28} 24h={r['weather']['next_24h_in']} 72h={r['weather']['next_72h_in']}")
