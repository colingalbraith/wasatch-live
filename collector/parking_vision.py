"""Count cars in parking-lot webcam frames and estimate fill + time-to-full.

Free and local: an off-the-shelf YOLO detector (ultralytics) on CPU/GPU.
Sources: a still-image URL (`image_url`) or a YouTube livestream (`youtube`),
whose current frame is grabbed with yt-dlp + ffmpeg. Distant cars are tiny, so
frames are cut into overlapping tiles, each detected at high resolution, and
the boxes merged. Each lot is an optional polygon in normalized image
coordinates (draw it with site/calibrate.html; default = whole frame).
Capacity is the configured number, raised automatically if more cars are ever
counted, so fill % stays honest about the detector's own undercount.
"""
import csv
import datetime as dt
import io
import os
import subprocess

import numpy as np

from .common import DATA, SITE_DATA, http_get

HISTORY = DATA / "history" / "lots.csv"
VEHICLE_CLASSES = {2, 5, 7}  # COCO: car, bus, truck
FULL = [[0, 0], [1, 0], [1, 1], [0, 1]]
_model = None


def _get_model(weights=None):
    global _model
    if _model is None:
        from ultralytics import YOLO
        name = weights or os.environ.get("YOLO_WEIGHTS", "yolo11m.pt")
        path = DATA / "models" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _model = YOLO(str(path) if path.exists() else name)
    return _model


def point_in_polygon(x, y, poly):
    """Ray casting; poly = [[x,y], ...] in same coords as (x, y)."""
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xin = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < xin:
                inside = not inside
    return inside


def count_in_polygon(boxes, polygon, width, height, min_conf=0.25):
    """boxes: iterable of (x1, y1, x2, y2, conf, cls) in pixels."""
    n = 0
    for x1, y1, x2, y2, conf, cls in boxes:
        if int(cls) not in VEHICLE_CLASSES or conf < min_conf:
            continue
        cx, cy = (x1 + x2) / 2 / width, (y1 + y2) / 2 / height
        if point_in_polygon(cx, cy, polygon):
            n += 1
    return n


def detect(image_bgr, conf=0.25):
    res = _get_model()(image_bgr, conf=conf, verbose=False, imgsz=1280)[0]
    b = res.boxes
    xyxy = b.xyxy.cpu().numpy()
    return [(*xyxy[i], float(b.conf[i]), int(b.cls[i])) for i in range(len(xyxy))]


def detect_tiled(img, rows=2, cols=3, overlap=0.25, conf=0.2):
    """Whole-frame pass + overlapping high-res tiles, merged with NMS.
    Returns boxes like detect(): (x1, y1, x2, y2, conf, cls)."""
    import torch
    import torchvision
    m = _get_model()
    H, W = img.shape[:2]
    th, tw = int(H / (rows - (rows - 1) * overlap)), int(W / (cols - (cols - 1) * overlap))
    raw = []
    def add(res, x0=0, y0=0):
        for b in res.boxes:
            if int(b.cls) in VEHICLE_CLASSES:
                x1, y1, x2, y2 = b.xyxy[0].tolist()
                raw.append((x1 + x0, y1 + y0, x2 + x0, y2 + y0, float(b.conf), int(b.cls)))
    for r in range(rows):
        for c in range(cols):
            y0, x0 = min(H - th, int(r * th * (1 - overlap))), min(W - tw, int(c * tw * (1 - overlap)))
            add(m(img[y0:y0 + th, x0:x0 + tw], imgsz=1280, conf=conf, verbose=False)[0], x0, y0)
    add(m(img, imgsz=1920, conf=conf, verbose=False)[0])
    if not raw:
        return []
    B = torch.tensor([r[:4] for r in raw])
    keep = torchvision.ops.nms(B, torch.tensor([r[4] for r in raw]), 0.4).tolist()
    kept = [raw[i] for i in keep]
    out = []
    for i, a in enumerate(kept):  # drop tile-edge fragments sitting inside a bigger box
        area = (a[2] - a[0]) * (a[3] - a[1])
        if not any(j != i and (b[2] - b[0]) * (b[3] - b[1]) > area and
                   max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1])) > 0.7 * area
                   for j, b in enumerate(kept)):
            out.append(a)
    return out


def detect_lot(img, focus=None):
    """detect_tiled plus extra zoomed tiles over the far rows (focus = [x0, y0, x1, y1], normalized)."""
    import torch
    import torchvision
    boxes = detect_tiled(img)
    if focus:
        m = _get_model()
        H, W = img.shape[:2]
        x0, y0, x1, y1 = int(focus[0] * W), int(focus[1] * H), int(focus[2] * W), int(focus[3] * H)
        crop = img[y0:y1, x0:x1]
        h, w = crop.shape[:2]
        cols, ov = 6, 0.3
        tw = int(w / (cols - (cols - 1) * ov))
        for c in range(cols):
            tx = min(w - tw, int(c * tw * (1 - ov)))
            for b in m(crop[:, tx:tx + tw], imgsz=1280, conf=0.15, verbose=False)[0].boxes:
                if int(b.cls) in VEHICLE_CLASSES:
                    a1, b1, a2, b2 = b.xyxy[0].tolist()
                    boxes.append((a1 + tx + x0, b1 + y0, a2 + tx + x0, b2 + y0, float(b.conf), int(b.cls)))
        B = torch.tensor([b[:4] for b in boxes])
        keep = torchvision.ops.nms(B, torch.tensor([b[4] for b in boxes]), 0.35).tolist()
        boxes = [boxes[i] for i in keep]
    return boxes


def _blocks(img, poly, block):
    """Per-block LAB stats inside a polygon: (x, y, L mean, L std, a mean, b mean)."""
    import cv2
    H, W = img.shape[:2]
    mask = np.zeros((H, W), np.uint8)
    cv2.fillPoly(mask, [np.array([[int(x * W), int(y * H)] for x, y in poly], np.int32)], 1)
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)
    out = []
    for y in range(0, H - block, block):
        for x in range(0, W - block, block):
            if mask[y + block // 2, x + block // 2]:
                b = lab[y:y + block, x:x + block]
                out.append((x, y, b[..., 0].mean(), b[..., 0].std(), b[..., 1].mean(), b[..., 2].mean()))
    return out


def snow_cover(img, poly, ref_poly):
    """Share of a zone that isn't snow, judged against open snow in the same frame
    (ref_poly), so shade, camera tint and time of day cancel out. Used for rows
    packed too tightly for the detector to separate cars. Returns (cover, occupied blocks)."""
    block = max(6, round(img.shape[1] / 240))
    ref = np.array([c[2:] for c in _blocks(img, ref_poly, block)])
    L, Ls, A, B = np.median(ref, axis=0)
    cells = _blocks(img, poly, block)
    occ = [(x, y) for x, y, l, ls, a, b in cells
           if ls > max(10, 2.5 * Ls) or l < L - 28 or abs(a - A) + abs(b - B) > 14]
    return len(occ) / max(1, len(cells)), occ, block


def edge_density(img, poly):
    """Share of edge pixels inside a polygon, measured at 1280 px wide so the
    numbers don't depend on stream resolution. Packed far rows are a dense mesh
    of roofs, windows and gaps; plowed snow is smooth. Robust to sun, shade and
    dusk tint, which fool a colour test. Returns (density, edge pixels at 1280 wide)."""
    import cv2
    h, w = img.shape[:2]
    small = cv2.resize(img, (1280, round(h * 1280 / w)), interpolation=cv2.INTER_AREA) if w != 1280 else img
    H, W = small.shape[:2]
    g = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (3, 3), 0)
    e = cv2.Canny(g, 50, 130) > 0
    mask = np.zeros((H, W), np.uint8)
    cv2.fillPoly(mask, [np.array([[int(x * W), int(y * H)] for x, y in poly], np.int32)], 1)
    return float(e[mask > 0].mean()), (e & (mask > 0)), W / w


def read_zones(img, cam):
    """Estimate cars per zone. Returns (zones, boxes drawn).
    zone: {name, method, capacity, cars, fill, polygon}"""
    zones = cam.get("zones") or [{"name": cam["lot"], "polygon": cam.get("polygon") or FULL, "capacity": cam["capacity"]}]
    boxes = detect_lot(img, cam.get("focus"))
    H, W = img.shape[:2]
    out, drawn = [], []
    for z in zones:
        cap = z["capacity"]
        if z.get("method") == "edges":
            # calibrated on a full day of frames: edge_empty = plowed and empty, edge_full = packed
            dens, emask, sc = edge_density(img, z["polygon"])
            fill = min(1.0, max(0.0, (dens - z["edge_empty"]) / (z["edge_full"] - z["edge_empty"])))
            cars, extra = round(fill * cap), {"edges": round(dens, 3), "emask": emask, "scale": sc}
        elif z.get("method") == "cover":
            cov, occ, block = snow_cover(img, z["polygon"], cam["snow_ref"])
            fill = min(1.0, cov / z.get("full_cover", 0.85))
            cars, extra = round(fill * cap), {"cover": round(cov, 2), "blocks": occ, "block": block}
        else:
            mine = [b for b in boxes if point_in_polygon((b[0] + b[2]) / 2 / W, (b[1] + b[3]) / 2 / H, z["polygon"])]
            drawn += mine
            cars, extra = min(len(mine), cap), {"detected": len(mine)}
            fill = cars / cap
        out.append({"name": z["name"], "method": z.get("method", "count"), "capacity": cap,
                    "cars": cars, "fill": fill, "polygon": z["polygon"], **extra})
    return out, drawn


def youtube_frames(video_id, n=3, gap_s=4, max_height=1080):
    """n frames of a YouTube livestream, gap_s seconds apart (yt-dlp finds the
    HLS URL once, ffmpeg grabs each frame)."""
    import time
    import cv2
    import yt_dlp
    with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True,
                           "format": f"bv*[height<={max_height}]/b"}) as ydl:
        info = ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    url = info.get("url") or info["requested_formats"][0]["url"]
    frames = []
    for i in range(n):
        if i:
            time.sleep(gap_s)
        jpg = subprocess.run(["ffmpeg", "-loglevel", "error", "-live_start_index", "-1", "-i", url,
                              "-frames:v", "1", "-f", "image2pipe", "-vcodec", "mjpeg", "-"],
                             capture_output=True, timeout=60, check=True).stdout
        img = cv2.imdecode(np.frombuffer(jpg, dtype=np.uint8), cv2.IMREAD_COLOR)
        if img is not None:
            frames.append(img)
    if not frames:
        raise ValueError(f"no frame from youtube {video_id}")
    return frames


def lot_frames(cam):
    """Frames for one lot cam. YouTube blocks stream downloads from cloud servers
    ("confirm you're not a bot"), so when that fails and the channel publishes a
    real live thumbnail (thumbnail: true in resorts.yaml), count from that instead:
    one 1280x720 frame YouTube refreshes every few minutes."""
    if not cam.get("youtube"):
        return [fetch_frame(cam["image_url"])]
    try:
        return youtube_frames(cam["youtube"])
    except Exception:  # noqa: BLE001
        if not cam.get("thumbnail"):
            raise
        import time
        return [fetch_frame(f"https://i.ytimg.com/vi/{cam['youtube']}/maxresdefault_live.jpg?t={int(time.time())}")]


def fetch_frame(url):
    import cv2
    r = http_get(url, as_json=False, timeout=20)
    arr = np.frombuffer(r.content, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"not an image: {url}")
    return img


def eta_to_full(points, capacity, now=None, window_min=60):
    """points: [(datetime, count)], oldest first. Linear fit over last hour.

    Returns minutes until count reaches capacity, or None if not filling.
    """
    now = now or (points[-1][0] if points else dt.datetime.now(dt.timezone.utc))
    recent = [(t, c) for t, c in points if (now - t).total_seconds() <= window_min * 60]
    if len(recent) < 3:
        return None
    t0 = recent[0][0]
    xs = np.array([(t - t0).total_seconds() / 60 for t, _ in recent])
    ys = np.array([c for _, c in recent], dtype=float)
    slope, intercept = np.polyfit(xs, ys, 1)
    if slope <= 0.05:  # < 3 cars/hour: not meaningfully filling
        return None
    current = slope * xs[-1] + intercept
    eta = max(0, round((capacity - current) / slope))
    return eta if eta <= 180 else None  # beyond ~3 h a straight-line guess is noise


def _max_seen(resort, lot):
    best = 0
    if HISTORY.exists():
        with open(HISTORY) as f:
            for row in csv.DictReader(f):
                if row["resort"] == resort and row["lot"] == lot:
                    best = max(best, int(row["count"]))
    return best


def _history(resort, lot):
    pts = []
    if not HISTORY.exists():
        return pts
    with open(HISTORY) as f:
        for row in csv.DictReader(f):
            if row["resort"] == resort and row["lot"] == lot:
                pts.append((dt.datetime.fromisoformat(row["time"]), int(row["count"])))
    return pts[-30:]


def _append(resort, lot, t, count):
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    new = not HISTORY.exists()
    with open(HISTORY, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["time", "resort", "lot", "count"])
        w.writerow([t.isoformat(), resort, lot, count])


def save_annotated(img, boxes, zones, path, width=1280):
    """The counted frame: vehicles boxed, packed rows shaded, every zone outlined
    and labelled with its reading. Small enough for the site."""
    import cv2
    out = img.copy()
    h, w = out.shape[:2]
    LAV, PINK = (255, 164, 143), (154, 107, 255)  # BGR: hero lavender, hero pink
    t = max(2, round(w / 640))
    for z in zones:
        if z["method"] == "cover":
            shade = out.copy()
            for x, y in z["blocks"]:
                cv2.rectangle(shade, (x, y), (x + z["block"], y + z["block"]), PINK, -1)
            out = cv2.addWeighted(shade, 0.35, out, 0.65, 0)
        elif z["method"] == "edges" and z.get("emask") is not None:
            m = z["emask"]
            if m.shape[:2] != (h, w):
                m = cv2.resize(m.astype(np.uint8), (w, h), interpolation=cv2.INTER_NEAREST) > 0
            m = cv2.dilate(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
            shade = out.copy(); shade[m] = PINK
            out = cv2.addWeighted(shade, 0.35, out, 0.65, 0)
    for x1, y1, x2, y2, *_ in boxes:
        cv2.rectangle(out, (int(x1), int(y1)), (int(x2), int(y2)), LAV, t, cv2.LINE_AA)
    fs = w / 1600
    for z in zones:
        pts = np.array([[int(x * w), int(y * h)] for x, y in z["polygon"]], np.int32)
        if z["polygon"] != FULL:
            cv2.polylines(out, [pts], True, (255, 255, 255), max(1, t - 1), cv2.LINE_AA)
        label = f'{z["name"]}: {z["cars"]}/{z["capacity"]}' + (" (est.)" if z["method"] in ("cover", "edges") else "")
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, fs, max(1, t - 1))
        x, y = int(pts[:, 0].min()) + 8, int(pts[:, 1].min()) + th + 10  # inside the zone, top-left
        x, y = min(max(4, x), w - tw - 10), max(th + 10, y)
        cv2.rectangle(out, (x - 5, y - th - 6), (x + tw + 5, y + 6), (12, 7, 7), -1)
        cv2.putText(out, label, (x, y), cv2.FONT_HERSHEY_SIMPLEX, fs, (255, 255, 255), max(1, t - 1), cv2.LINE_AA)
    if w > width:
        out = cv2.resize(out, (width, round(h * width / w)), interpolation=cv2.INTER_AREA)
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), out, [cv2.IMWRITE_JPEG_QUALITY, 80])


def measure(lot_cams):
    """Returns {resort_id: [lot result, ...]}."""
    out = {}
    now = dt.datetime.now(dt.timezone.utc)
    for cam in lot_cams or []:
        res = {"lot": cam["lot"], "image": cam.get("image_url"), "youtube": cam.get("youtube")}
        try:
            imgs = lot_frames(cam)
            # median over a few frames: people walking past or one missed car don't swing it
            runs = []
            for im in imgs:
                zones, bx = read_zones(im, cam)
                runs.append((sum(z["cars"] for z in zones), im, zones, bx))
            count = int(np.median([r[0] for r in runs]))
            c, im, zones, bx = min(runs, key=lambda r: abs(r[0] - count))  # frame closest to the median
            slug = f"{cam['resort']}-{''.join(ch if ch.isalnum() else '-' for ch in cam['lot'].lower())}"
            save_annotated(im, bx, zones, SITE_DATA / "lots" / f"{slug}.jpg")
            res["frame"] = f"data/lots/{slug}.jpg?t={int(now.timestamp())}"
            res["frame_cars"] = c
            res["zones"] = [{k: z[k] for k in ("name", "method", "cars", "capacity")} for z in zones]
            # zoned lots are calibrated by hand; a single uncalibrated area learns its max
            cap = sum(z["capacity"] for z in zones) if cam.get("zones") else \
                max(cam["capacity"], _max_seen(cam["resort"], cam["lot"]), count)
            _append(cam["resort"], cam["lot"], now, count)
            pts = _history(cam["resort"], cam["lot"])
            res.update({
                "cars": count, "capacity": cap,
                "fill_pct": min(100, round(100 * count / cap)),
                "minutes_to_full": eta_to_full(pts, cap, now),
                "measured_at": now.isoformat(),
                # today's readings for the "lots filling" chart
                "history": [{"t": t.isoformat(), "pct": min(100, round(100 * c / cap))}
                            for t, c in pts if (now - t).total_seconds() < 12 * 3600],
            })
        except Exception as e:  # noqa: BLE001
            res["error"] = str(e)[:200]
        out.setdefault(cam["resort"], []).append(res)
    return out


if __name__ == "__main__":  # quick manual test: python -m collector.parking_vision <image>
    import sys
    import cv2
    img = cv2.imread(sys.argv[1])
    boxes = detect_tiled(img)
    full = [[0, 0], [1, 0], [1, 1], [0, 1]]
    print("vehicles in frame:", count_in_polygon(boxes, full, img.shape[1], img.shape[0]))
