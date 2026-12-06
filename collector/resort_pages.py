"""Render resort status/parking pages with a headless browser and extract facts.

Resort sites load their numbers with JavaScript, so plain HTTP isn't enough.
Extraction has two layers:
  1. Regex heuristics (free, always on).
  2. Optional LLM extraction (ANTHROPIC_API_KEY set) -- only called when the
     page text changed since last run, so cost stays around a few $/month.
"""
import hashlib
import json
import os
import re

import requests

from .common import CACHE, read_json, write_json

PAGE_CACHE = CACHE / "pages.json"
CAM_HINTS = ("webcam", "cam", "roundshot", "hdontap", "panomax", "brownrice",
             "prismcam", "camstreamer", "ipcamlive", "snowstake", "snow-stake")
LLM_MODEL = os.environ.get("LLM_MODEL", "claude-haiku-5-5")


def render(urls, timeout_ms=30000):
    """Return {url: {"text": str, "images": [..], "frames": [..]}}."""
    from playwright.sync_api import sync_playwright

    out = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(user_agent=os.environ.get(
            "BROWSER_UA",
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"))
        for url in urls:
            page = ctx.new_page()
            try:
                # resort sites stream video + analytics forever, so "networkidle" never
                # fires: load the DOM, then give client-side rendering a few seconds.
                page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                try:
                    page.wait_for_load_state("load", timeout=10000)
                except Exception:  # noqa: BLE001
                    pass
                page.wait_for_timeout(int(os.environ.get("PAGE_SETTLE_MS", "4000")))
                text = page.inner_text("body")
                images = page.eval_on_selector_all(
                    "img", "els => els.map(e => e.currentSrc || e.src).filter(Boolean)")
                frames = page.eval_on_selector_all(
                    "iframe", "els => els.map(e => e.src).filter(Boolean)")
                out[url] = {"text": text, "images": images, "frames": frames}
            except Exception as e:  # noqa: BLE001
                out[url] = {"error": str(e)[:200]}
            finally:
                page.close()
        browser.close()
    return out


def find_cams(images, frames):
    seen, cams = set(), []
    for u in list(images) + list(frames):
        lu = u.lower()
        if any(h in lu for h in CAM_HINTS) and u not in seen and not lu.endswith(".svg"):
            seen.add(u)
            cams.append(u)
    return cams[:8]


_NUM = r"(\d{1,3})"


def heuristics(text):
    t = " ".join(text.split())
    low = t.lower()
    facts = {}
    m = re.search(_NUM + r"\s*(?:of|/)\s*" + _NUM + r"\s*lifts", low) or \
        re.search(r"lifts?\s*(?:open)?\s*:?\s*" + _NUM + r"\s*(?:of|/)\s*" + _NUM, low)
    # sanity: no Wasatch resort has more than ~45 lifts; bigger numbers are run counts
    if m and 0 < int(m.group(2)) <= 45 and int(m.group(1)) <= int(m.group(2)):
        facts["lifts_open"], facts["lifts_total"] = int(m.group(1)), int(m.group(2))
    m = re.search(_NUM + r"\s*(?:of|/)\s*" + _NUM + r"\s*(?:runs|trails)", low)
    if m:
        facts["runs_open"], facts["runs_total"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"24\s*(?:hr|hour)s?[^0-9]{0,20}" + _NUM + r"\s*(?:\"|”|in\b|inches)", low)
    if m:
        facts["new_snow_24h_in"] = int(m.group(1))
    m = re.search(r"base[^0-9]{0,20}" + _NUM + r"\s*(?:\"|”|in\b|inches)", low)
    if m:
        facts["base_in"] = int(m.group(1))
    # only parking sell-outs count (site banners also announce sold-out lift tickets)
    for m in re.finditer(r"parking[^.!]{0,80}sold\s*out|sold\s*out[^.!]{0,40}parking", low):
        if not re.search(r"\bpass(es)?\b|season", m.group(0)):  # season parking passes != today's lot
            facts["parking_sold_out"] = True
            break
    if re.search(r"(lot|lots|parking)\s+(is|are)\s+(currently\s+)?full", low):
        facts["parking_full"] = True
    return facts


LLM_PROMPT = """You extract live ski-resort facts from page text.
Return ONLY a JSON object with these keys (null when not stated on the page):
lifts_open, lifts_total, runs_open, runs_total, new_snow_24h_in, base_in,
parking_status (one of "open", "filling", "full", "sold_out", "reservations_available", null),
road_note (short string or null), headline (one short sentence a skier cares about today, or null).
Never guess numbers. Page: {name} ({kind})
---
{text}"""


def llm_extract(name, kind, text):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json={"model": LLM_MODEL, "max_tokens": 400,
              "messages": [{"role": "user", "content": LLM_PROMPT.format(
                  name=name, kind=kind, text=text[:12000])}]},
        timeout=60,
    )
    r.raise_for_status()
    raw = r.json()["content"][0]["text"]
    m = re.search(r"\{.*\}", raw, re.S)
    return json.loads(m.group(0)) if m else None


def collect(resorts):
    """Returns {resort_id: {"facts": {...}, "cams": [...], "errors": [...]}}."""
    cache = read_json(PAGE_CACHE, {})
    jobs = [(r, kind, url) for r in resorts for kind, url in (r.get("pages") or {}).items()]
    rendered = render([u for _, _, u in jobs])
    out = {}
    for r, kind, url in jobs:
        slot = out.setdefault(r["id"], {"facts": {}, "cams": [], "errors": []})
        page = rendered.get(url) or {}
        if "error" in page:
            slot["errors"].append(f"{kind}: {page['error']}")
            continue
        slot["cams"] += [c for c in find_cams(page.get("images", []), page.get("frames", []))
                         if c not in slot["cams"]]
        if kind == "webcams":  # only harvest cam images here; no fact extraction / LLM
            continue
        text = page.get("text", "")
        slot["facts"].update(heuristics(text))
        h = hashlib.sha1(text.encode()).hexdigest()
        prev = cache.get(url, {})
        if prev.get("hash") == h:
            llm = prev.get("llm")
        else:
            try:
                llm = llm_extract(r["name"], kind, text)
            except Exception as e:  # noqa: BLE001
                llm = prev.get("llm")
                slot["errors"].append(f"llm {kind}: {str(e)[:120]}")
            cache[url] = {"hash": h, "llm": llm}
        if llm:
            slot["facts"].update({k: v for k, v in llm.items() if v is not None})
    write_json(PAGE_CACHE, cache)
    return out
