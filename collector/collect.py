"""One collection run: python -m collector.collect [--no-pages] [--no-vision]

Writes data/latest.json and site/data/latest.json. Each source is isolated,
so one broken site never blanks the dashboard.
"""
import argparse
import datetime as dt
import shutil

from . import drives, snotel, udot, weather
from .common import DATA, SITE_DATA, load_config, read_json, write_json
from .verdict import verdict


def run(pages=True, vision=True, alerts_on=True):
    cfg = load_config()
    resorts = cfg["resorts"]
    prev = {r["id"]: r for r in (read_json(DATA / "latest.json", {}) or {}).get("resorts", [])}
    errors = []
    out = []

    try:
        stations = snotel.ut_stations()
    except Exception as e:  # noqa: BLE001
        stations, _ = None, errors.append(f"snotel stations: {e}")

    try:
        conds, cams = udot.road_conditions(), udot.cameras()
    except Exception as e:  # noqa: BLE001
        conds, cams = None, None
        errors.append(f"udot: {e}")

    page_data = {}
    if pages:
        try:
            from . import resort_pages
            page_data = resort_pages.collect(resorts)
        except Exception as e:  # noqa: BLE001
            errors.append(f"pages: {e}")

    lots = {}
    if vision and cfg.get("lot_cams"):
        try:
            from . import parking_vision
            lots = parking_vision.measure(cfg["lot_cams"])
        except Exception as e:  # noqa: BLE001
            errors.append(f"vision: {e}")

    for r in resorts:
        old = prev.get(r["id"], {})
        item = {k: r.get(k) for k in ("id", "name", "area", "road", "lat", "lon", "parking", "pages", "youtube", "youtube_channel", "logo")}
        try:
            item["weather"] = weather.forecast(r["lat"], r["lon"])
        except Exception as e:  # noqa: BLE001
            item["weather"] = old.get("weather")
            errors.append(f"{r['id']} weather: {e}")
        try:
            item["snowpack"] = snotel.snowpack(r["lat"], r["lon"], stations) if stations else old.get("snowpack")
        except Exception as e:  # noqa: BLE001
            item["snowpack"] = old.get("snowpack")
            errors.append(f"{r['id']} snotel: {e}")
        road_cfg = (cfg.get("roads") or {}).get(r.get("road")) or {}
        if conds is not None:
            item["road_status"] = udot.match_road(conds, road_cfg.get("segments") or [r.get("road")])
        else:
            item["road_status"] = old.get("road_status")
        pd = page_data.get(r["id"]) or {}
        # fresh page read wins even when it found nothing; reuse the last run only if every page failed
        page_ok = bool(pd) and (pd.get("facts") or len(pd.get("errors", [])) < len(r.get("pages") or {}))
        item["facts"] = pd.get("facts", {}) if page_ok else (old.get("facts") or {})
        item["cams"] = (pd.get("cams") or old.get("cams") or [])[:6]
        on = udot.routes(road_cfg.get("segments") or [r.get("road") or ""]) | set(road_cfg.get("cam_routes") or [])
        item["road_cams"] = udot.cams_near(cams, r["lat"], r["lon"], limit=10, on_routes=on) if cams else old.get("road_cams", [])
        item["lots"] = lots.get(r["id"]) or old.get("lots") or []
        errors += [f"{r['id']} {e}" for e in pd.get("errors", [])]
        item["verdict"] = verdict(item)
        out.append(item)

    if cams:  # fresh UDOT list: drop cameras showing the "offline" placeholder
        live = udot.drop_offline({i["id"]: i["road_cams"] for i in out})
        for i in out:
            i["road_cams"] = live[i["id"]]

    drive_list = []
    if cfg.get("drives"):
        try:
            drive_list = drives.collect(cfg["drives"], out)
        except Exception as e:  # noqa: BLE001
            errors.append(f"drives: {e}")
            drive_list = (read_json(DATA / "latest.json", {}) or {}).get("drives", [])

    doc = {
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "is_sample": False,
        "resorts": out,
        "drives": drive_list,
        "errors": errors[-50:],
    }
    if alerts_on:
        try:
            from . import alerts
            alerts.check(prev, out)
        except Exception as e:  # noqa: BLE001
            errors.append(f"alerts: {e}")
    write_json(DATA / "latest.json", doc)
    SITE_DATA.mkdir(parents=True, exist_ok=True)
    shutil.copy(DATA / "latest.json", SITE_DATA / "latest.json")
    return doc


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-pages", action="store_true", help="skip headless-browser resort pages")
    ap.add_argument("--no-vision", action="store_true", help="skip parking-lot car counting")
    ap.add_argument("--no-alerts", action="store_true", help="skip ntfy push alerts")
    a = ap.parse_args()
    d = run(pages=not a.no_pages, vision=not a.no_vision, alerts_on=not a.no_alerts)
    print(f"{len(d['resorts'])} resorts, {len(d['errors'])} errors")
    for e in d["errors"]:
        print("  -", e)
