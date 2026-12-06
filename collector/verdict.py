"""Turn all signals for one resort into a single call a skier can act on."""


def verdict(r):
    """r: merged resort dict from collect.py. Returns {"label", "tone", "why"}."""
    road = r.get("road_status") or {}
    facts = r.get("facts") or {}
    snow = r.get("snowpack") or {}
    wx = r.get("weather") or {}
    lots = [l for l in r.get("lots") or [] if "fill_pct" in l]

    if road.get("severity") == 3:
        return {"label": "Road closed", "tone": "bad", "why": road.get("restriction")}

    new_snow = facts.get("new_snow_24h_in")
    if new_snow is None:
        new_snow = max(0, snow.get("change_24h_in") or 0)
    fill = max((l["fill_pct"] for l in lots), default=None)
    eta = min((l["minutes_to_full"] for l in lots if l.get("minutes_to_full") is not None),
              default=None)
    parking = facts.get("parking_status")
    sold_out = facts.get("parking_sold_out") or parking in ("sold_out",)
    full = facts.get("parking_full") or parking == "full" or (fill is not None and fill >= 97)

    if full:
        return {"label": "Parking full", "tone": "bad",
                "why": "Lots reported full. Take the bus or pick another resort."}
    if sold_out:
        return {"label": "Reservations sold out", "tone": "bad",
                "why": "Watch for cancellations or carpool to a no-reservation resort."}
    reasons = []
    if new_snow and new_snow >= 6:
        reasons.append(f'{new_snow:g}" new')
    if road.get("severity") == 2:
        reasons.append("traction law on")
    if eta is not None and eta <= 45:
        return {"label": f"Go now: full in ~{eta} min", "tone": "warn",
                "why": ", ".join(reasons + [f"lot {fill}% full"])}
    if new_snow and new_snow >= 6:
        return {"label": "Powder: go early", "tone": "good", "why": ", ".join(reasons)}
    if fill is not None and fill >= 75:
        return {"label": "Filling up", "tone": "warn", "why": f"lot {fill}% full"}
    if (wx.get("next_24h_in") or 0) >= 6:
        return {"label": "Storm incoming", "tone": "good",
                "why": f'{wx["next_24h_in"]:g}" forecast next 24h'}
    return {"label": "Good to go", "tone": "ok", "why": ", ".join(reasons) or None}
