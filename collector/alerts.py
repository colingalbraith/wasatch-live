"""Free push alerts through ntfy (https://ntfy.sh): no accounts, no database.

Subscribers choose resorts and alert types on the site, which maps their picks
to the fewest ntfy topics. Every alert is published to four topics:

  <prefix>-<resort>          everything for one resort
  <prefix>-<resort>-<type>   one type for one resort
  <prefix>-all               everything, every resort
  <prefix>-all-<type>        one type, every resort

Types and rules (America/Denver time):
  parking  lot passes 75% ("filling"), then 90% / sold out / full     once per lot per day
  roads    canyon road restriction starts, changes, or lifts            every change
  powder   6"+ new snow, sent from 5am (the first morning run)          once per day
  storm    12"+ forecast over the next 3 days                           once per storm

  Quiet hours 9pm-5am: nothing is sent except road closures; anything still
  true at 5am goes out then. At most 3 alerts per resort per day (closures
  exempt). Alerts are condition-based ("announced yet?"), so a missed or
  quiet-hour reading is never lost and never repeated.

Env:
  NTFY_PREFIX   topic prefix; must match ntfyPrefix in site/config.js (default wasatch-live)
  NTFY_SERVER   default https://ntfy.sh
  SITE_URL      opened when a notification is tapped
  ALERTS        "on" to send, "dry" to print instead (default), "off" to skip
"""
import datetime as dt
import os
from zoneinfo import ZoneInfo

import requests

from .common import CACHE, read_json, write_json

STATE = CACHE / "alerts_state.json"
PREFIX = os.environ.get("NTFY_PREFIX", "wasatch-live")
SERVER = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
SITE_URL = os.environ.get("SITE_URL", "")
MODE = os.environ.get("ALERTS", "dry").lower()
TZ = ZoneInfo("America/Denver")
TYPES = ("parking", "roads", "powder", "storm")
QUIET = (21, 5)          # 9pm-5am
DAILY_CAP = 3
POWDER_IN, STORM_IN = 6, 12


def _fill(r):
    return max((l["fill_pct"] for l in r.get("lots") or [] if l.get("fill_pct") is not None), default=None)


def _eta(r):
    return min((l["minutes_to_full"] for l in r.get("lots") or [] if l.get("minutes_to_full") is not None), default=None)


def _new_snow(r):
    f = (r.get("facts") or {}).get("new_snow_24h_in")
    if f is None:
        f = max(0, (r.get("snowpack") or {}).get("change_24h_in") or 0)
    return f or 0


def _road(r):
    s = r.get("road_status") or {}
    d = s.get("restriction")
    return (d if d and d.lower() != "none" else None), s.get("severity") or 0


def _parking_level(r):
    f = r.get("facts") or {}
    fill = _fill(r)
    if f.get("parking_full") or f.get("parking_status") == "full" or (fill is not None and fill >= 97):
        return 3, "full"
    if f.get("parking_sold_out") or f.get("parking_status") == "sold_out":
        return 3, "sold out"
    if fill is not None and fill >= 90:
        return 2, "almost full"
    if fill is not None and fill >= 75:
        return 1, "filling"
    return 0, None


def candidates(r, st, today):
    """Alerts this resort should announce now, given what it has already announced.
    Returns [(type, key, title, message, priority, tags, urgent)] and updates st in place
    for conditions that cleared (so they can fire again next time)."""
    name, out = r["name"], []

    # parking: escalate once per level per day
    lvl, word = _parking_level(r)
    if st.get("parking_day") != today:
        st["parking_day"], st["parking_lvl"] = today, 0
    if lvl > st.get("parking_lvl", 0):
        fill, eta = _fill(r), _eta(r)
        if word in ("full", "sold out"):
            msg = "Reservations are sold out." if word == "sold out" else "Lots reported full. Take the bus or pick another resort."
        else:
            msg = f"Lot {fill}% full" + (f", full in about {eta} min." if eta is not None else ".")
        out.append(("parking", f"parking:{lvl}", f"{name}: parking {word}", msg,
                    "high" if lvl >= 2 else "default", "car", False))

    # roads: every change, including the all-clear
    restr, sev = _road(r)
    where = (r.get("road_status") or {}).get("segment") or r.get("road")
    if restr != st.get("road"):
        if restr:
            out.append(("roads", f"road:{restr}", f"{where}: {restr}", f"{restr} on {where}, the drive to {name}.",
                        "urgent" if sev >= 3 else "high", "construction", sev >= 3))
        elif st.get("road"):
            out.append(("roads", "road:clear", f"{where}: restriction lifted",
                        f"{st['road']} lifted on {where}, the drive to {name}.", "default", "white_check_mark", False))

    # powder: once per day, first run from 5am
    ns = _new_snow(r)
    if ns >= POWDER_IN and st.get("powder_day") != today:
        out.append(("powder", "powder", f'{name}: {ns:g}" new snow', f'{ns:g}" in the last 24 hours. Go early.',
                    "default", "snowflake", False))

    # storm: once per storm (re-arms when the forecast drops back under the line)
    storm = (r.get("weather") or {}).get("next_72h_in") or 0
    if storm < STORM_IN:
        st["storm"] = False
    elif not st.get("storm"):
        out.append(("storm", "storm", f'{name}: {storm:g}" forecast', f'{storm:g}" of snow forecast over the next 3 days.',
                    "default", "cloud_with_snow", False))
    return out


def _mark(r, st, kind, key):
    if kind == "parking":
        st["parking_lvl"] = int(key.split(":")[1])
    elif kind == "roads":
        st["road"] = _road(r)[0]
    elif kind == "powder":
        st["powder_day"] = st["today"]
    elif kind == "storm":
        st["storm"] = True


def post(topic, title, message, priority="default", tags=""):
    if MODE == "dry":
        print(f"  [alert dry-run] {topic}: {title} | {message}")
        return
    headers = {"Title": title.encode("utf-8"), "Priority": priority, "Tags": tags}
    if SITE_URL:
        headers["Click"] = SITE_URL
    requests.post(f"{SERVER}/{topic}", data=message.encode("utf-8"), headers=headers, timeout=15)


def topics(resort_id, kind):
    return [f"{PREFIX}-{resort_id}", f"{PREFIX}-{resort_id}-{kind}", f"{PREFIX}-all", f"{PREFIX}-all-{kind}"]


def check(prev, resorts, now=None):
    """Announce what's newly true. prev is only used to skip the very first run,
    so a fresh install doesn't fire a burst of alerts for existing conditions."""
    if MODE == "off":
        return []
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(TZ)
    today = now.date().isoformat()
    quiet = now.hour >= QUIET[0] or now.hour < QUIET[1]
    state = read_json(STATE, {}) or {}
    first_run = not prev and not state
    sent, shared = [], set()   # shared: road alerts already posted to the all-resort topics this run
    for r in resorts:
        st = state.setdefault(r["id"], {})
        st["today"] = today
        if st.get("count_day") != today:
            st["count_day"], st["count"] = today, 0
        for kind, key, title, msg, prio, tags, urgent in candidates(r, st, today):
            if first_run:                      # baseline only
                _mark(r, st, kind, key)
                continue
            if quiet and not urgent:
                continue                       # still true at 5am -> announced then
            if st["count"] >= DAILY_CAP and not urgent:
                continue
            tps = topics(r["id"], kind)
            if kind == "roads":                # Alta + Snowbird share SR-210: one post to the all topics
                if title in shared:
                    tps = tps[:2]
                shared.add(title)
            for t in tps:
                post(t, title, msg, prio, tags)
            _mark(r, st, kind, key)
            st["count"] += 0 if urgent else 1
            sent.append(title)
    write_json(STATE, state)
    return sent
