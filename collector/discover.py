"""Run once (and whenever a resort redesigns its site):

    python -m collector.discover

For every configured page it records: whether it loaded, JSON feeds the page
calls (often a cleaner source than the HTML), candidate webcam image URLs, and
a full-page screenshot in data/discovery/. Use the webcam URLs + screenshots
with site/calibrate.html to set up lot_cams in resorts.yaml.
"""
import json

from .common import DATA, load_config, write_json

OUT = DATA / "discovery"


def main():
    from playwright.sync_api import sync_playwright

    from .resort_pages import find_cams

    cfg = load_config()
    OUT.mkdir(parents=True, exist_ok=True)
    report = {}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1400, "height": 1000})
        for r in cfg["resorts"]:
            for kind, url in (r.get("pages") or {}).items():
                page = ctx.new_page()
                feeds = []
                page.on("response", lambda resp, feeds=feeds: feeds.append(resp.url)
                        if "json" in (resp.headers.get("content-type") or "") else None)
                entry = {"url": url}
                try:
                    resp = page.goto(url, wait_until="domcontentloaded", timeout=45000); page.wait_for_timeout(4000)
                    entry["status"] = resp.status if resp else None
                    entry["final_url"] = page.url
                    imgs = page.eval_on_selector_all("img", "e => e.map(x => x.currentSrc || x.src)")
                    frames = page.eval_on_selector_all("iframe", "e => e.map(x => x.src)")
                    entry["webcam_candidates"] = find_cams(imgs, frames)
                    entry["json_feeds"] = sorted(set(feeds))[:30]
                    shot = OUT / f"{r['id']}_{kind}.png"
                    page.screenshot(path=str(shot), full_page=True)
                    entry["screenshot"] = str(shot)
                except Exception as e:  # noqa: BLE001
                    entry["error"] = str(e)[:300]
                finally:
                    page.close()
                report.setdefault(r["id"], {})[kind] = entry
                print(f"{r['id']:>14} {kind:<8} {entry.get('status', 'ERR')} "
                      f"cams={len(entry.get('webcam_candidates', []))} "
                      f"feeds={len(entry.get('json_feeds', []))}")
        browser.close()
    write_json(OUT / "report.json", report)
    print(f"\nReport: {OUT / 'report.json'}")
    print(json.dumps({k: {kk: vv.get('error') for kk, vv in v.items() if vv.get('error')}
                      for k, v in report.items()}, indent=1))


if __name__ == "__main__":
    main()
