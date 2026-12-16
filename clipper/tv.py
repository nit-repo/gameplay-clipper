"""TV layout: gameplay is warped onto the screen of a room image; glare, the room cutout and captions sit on top.

Room pack (built once per image, cached by content hash):
  1. extend the room image to 1080x1920 (blurred mirror on the sides if it is narrower than 9:16)
  2. detect the dark screen panel (flat dark band between thin black bezel lines, else largest dark flat quad)
  3. write room_cutout.png (room with the screen polygon transparent) and glare.png (soft highlight on the screen)
"""
from __future__ import annotations
import hashlib
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
import cv2
import numpy as np

W, H = 1080, 1920
VERSION = 1
FONTS = ["arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "NotoSans-Bold.ttf"]


class RoomError(Exception):
    pass


@dataclass
class RoomPack:
    dir: Path
    corners: list          # TL, TR, BR, BL on the 1080x1920 canvas
    bbox: tuple            # x, y, w, h (even ints)
    caption_box: tuple     # x0, y0, x1, y1 on the wall above the screen

    @property
    def aspect(self):
        return self.bbox[2] / self.bbox[3]


def _order(pts):
    pts = np.array(pts, np.float32).reshape(4, 2)
    s, d = pts.sum(1), np.diff(pts, axis=1).ravel()
    return np.array([pts[np.argmin(s)], pts[np.argmin(d)], pts[np.argmax(s)], pts[np.argmax(d)]], np.float32)


def detect_panel(img) -> np.ndarray:
    """Return TL, TR, BR, BL of the dark screen panel in image coordinates."""
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    h, w = g.shape
    # (a) flat dark band between two thin, nearly black full-width bezel lines
    full = (g < 12).mean(1) > 0.9
    bands, y = [], 0
    while y < h:
        if full[y]:
            y0 = y
            while y < h and full[y]:
                y += 1
            if y - y0 <= 40:
                bands.append((y0, y))
        else:
            y += 1
    best = None
    for (_, a), (b, _) in zip(bands, bands[1:]):
        if not 0.12 * h <= b - a <= 0.6 * h:
            continue
        inner = g[a:b]
        if inner.mean() < 70 and inner.std(1).mean() < 8:
            if best is None or (b - a) > (best[1] - best[0]):
                best = (a, b)
    if best:
        a, b = best
        cols = g[a:b].mean(0)
        ok = np.where(cols < 70)[0]
        x0, x1 = (int(ok.min()), int(ok.max()) + 1) if len(ok) else (0, w)
        return np.array([[x0, a], [x1, a], [x1, b], [x0, b]], np.float32)
    # (b) fallback: largest dark, flat, roughly rectangular region
    bl = cv2.blur(g, (9, 9))
    sd = np.sqrt(np.maximum(cv2.blur(g * g, (9, 9)) - bl * bl, 0))
    mask = ((bl < 60) & (sd < 6)).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    cnts = [c for c in cnts if cv2.contourArea(c) > 0.08 * w * h]
    if not cnts:
        raise RoomError("could not find a dark screen panel in the room image")
    c = max(cnts, key=cv2.contourArea)
    ap = cv2.approxPolyDP(c, 0.02 * cv2.arcLength(c, True), True)
    quad = ap.reshape(-1, 2) if len(ap) == 4 else cv2.boxPoints(cv2.minAreaRect(c))
    return _order(quad)


def _extend(img):
    """Scale to 1080x1920 height; extend the sides with a blurred mirror if narrower than 9:16, centre-crop if wider."""
    h, w = img.shape[:2]
    s = H / h
    r = cv2.resize(img, (int(round(w * s)), H), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    wc = r.shape[1]
    if wc >= W:
        left = (wc - W) // 2
        return r[:, left:left + W], s, -left
    left = (W - wc) // 2
    out = cv2.copyMakeBorder(r, 0, 0, left, W - wc - left, cv2.BORDER_REFLECT_101)
    blur = cv2.GaussianBlur(out, (0, 0), 14)
    m = np.zeros((H, W), np.float32)
    m[:, :left] = 1; m[:, left + wc:] = 1
    m = cv2.GaussianBlur(m, (0, 0), 6)[..., None]
    return (out * (1 - m) + blur * m).astype(np.uint8), s, left


def prepare(room_path, cache_dir, corners=None) -> RoomPack:
    p = Path(room_path)
    if not p.is_file():
        raise RoomError(f"room image not found: {p}")
    key = hashlib.sha1(p.read_bytes() + f"|v{VERSION}|{json.dumps(corners)}".encode()).hexdigest()[:16]
    d = Path(cache_dir) / "tv_room" / key
    meta = d / "pack.json"
    if meta.exists():                                       # unchanged image: reuse the pack
        m = json.loads(meta.read_text())
        return RoomPack(d, m["corners"], tuple(m["bbox"]), tuple(m["caption_box"]))
    img = cv2.imread(str(p))
    if img is None:
        raise RoomError(f"cannot read room image: {p}")
    raw = _order(corners) if corners else detect_panel(img)
    canvas, s, off = _extend(img)
    ih, iw = img.shape[:2]
    q = (raw * s + np.array([off, 0], np.float32)).astype(np.float32)
    for i in range(4):                                      # a panel touching the image edge continues into the extension
        if raw[i, 0] <= 2:
            q[i, 0] = 0
        elif raw[i, 0] >= iw - 3:
            q[i, 0] = W
    q = np.clip(q, 0, [W, H])
    x0, y0 = int(np.floor(q[:, 0].min())), int(np.floor(q[:, 1].min()))
    bw = int(np.ceil(q[:, 0].max())) - x0
    bh = int(np.ceil(q[:, 1].max())) - y0
    bw, bh = bw + bw % 2, bh + bh % 2
    if bw < 200 or bh < 120:
        raise RoomError("screen panel is too small to use")
    mask = np.zeros((H, W), np.uint8)
    cv2.fillPoly(mask, [np.round(q).astype(np.int32)], 255, cv2.LINE_AA)
    mask = cv2.erode(mask, np.ones((3, 3), np.uint8))
    d.mkdir(parents=True, exist_ok=True)
    cutout = np.dstack([canvas, 255 - mask])
    cv2.imwrite(str(d / "room_cutout.png"), cutout)
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    u = (xx - x0) / bw + 0.6 * (yy - y0) / bh
    a = 0.10 * np.exp(-((u - 0.55) / 0.12) ** 2) + 0.05 * np.exp(-(((xx - x0 - 0.2 * bw) ** 2 + (yy - y0 - 0.15 * bh) ** 2) / (2 * (0.35 * bw) ** 2)))
    a = a * cv2.GaussianBlur(mask, (0, 0), 1.5).astype(np.float32) / 255
    glare = np.dstack([np.full((H, W, 3), 255, np.uint8), (a * 255).astype(np.uint8)])
    cv2.imwrite(str(d / "glare.png"), glare)
    top = int(q[:, 1].min())
    cap = (60, max(0, top - 126), W - 60, max(0, top - 34))   # wall strip above the screen, never over gameplay
    meta.write_text(json.dumps({"corners": q.tolist(), "bbox": [x0, y0, bw, bh], "caption_box": cap}))
    return RoomPack(d, q.tolist(), (x0, y0, bw, bh), cap)


def _font(size, path=""):
    from PIL import ImageFont
    for name in ([path] if path else []) + FONTS:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def overlay_png(pack: RoomPack, out, caption="", font="") -> Path:
    """glare, then the room cutout, then the caption (the caption lives on the wall, outside the screen)."""
    from PIL import Image, ImageDraw
    base = Image.open(pack.dir / "glare.png").convert("RGBA")
    base.alpha_composite(Image.open(pack.dir / "room_cutout.png").convert("RGBA"))
    caption = " ".join((caption or "").split())
    if caption:
        x0, y0, x1, y1 = pack.caption_box
        bw, bh = x1 - x0, y1 - y0
        dr = ImageDraw.Draw(base)
        for size in range(54, 25, -2):
            f = _font(size, font)
            words, lines, cur = caption.split(), [], ""
            for wd in words:
                t = (cur + " " + wd).strip()
                if dr.textlength(t, font=f) <= bw or not cur:
                    cur = t
                else:
                    lines.append(cur); cur = wd
            lines.append(cur)
            lh = size * 1.15
            if len(lines) <= 2 and lh * len(lines) <= bh and all(dr.textlength(l, font=f) <= bw for l in lines):
                break
        else:
            lines = lines[:2]
        y = y0 + (bh - lh * len(lines)) / 2
        for l in lines:
            dr.text((W / 2, y), l, font=f, fill=(255, 255, 255, 255), anchor="ma", stroke_width=3, stroke_fill=(10, 0, 20, 255))
            y += lh
    base.save(out)
    return Path(out)


def trim_crop(src, start, dur) -> str | None:
    """Black-bar trim via cropdetect on a short sample from the middle of the clip."""
    t = start + max(0.0, dur / 2 - 1)
    r = subprocess.run(["ffmpeg", "-v", "info", "-ss", f"{t:.2f}", "-t", "2", "-i", str(src), "-an",
                        "-vf", "cropdetect=limit=24:round=2:reset=0", "-f", "null", "-"], capture_output=True, text=True)
    m = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", r.stderr)
    if not m:
        return None
    w, h, x, y = map(int, m[-1])
    return f"crop={w}:{h}:{x}:{y}"


def graph(pack: RoomPack, trim: str | None) -> str:
    """Video chain: trim bars -> crop to screen aspect -> scale -> place on canvas -> perspective warp -> overlay (input 1)."""
    x, y, bw, bh = pack.bbox
    a = pack.aspect
    chain = ([trim] if trim else []) + [f"crop='min(iw,ih*{a:.5f})':'min(ih,iw/{a:.5f})'", f"scale={bw}:{bh}", "setsar=1",
                                        f"pad={W}:{H}:{x}:{y}:black"]
    q = pack.corners                                       # TL, TR, BR, BL
    rect = [(x, y), (x + bw, y), (x + bw, y + bh), (x, y + bh)]
    if max(abs(q[i][0] - rect[i][0]) + abs(q[i][1] - rect[i][1]) for i in range(4)) > 1.5:
        tl, tr, br, bl = q
        chain.append(f"perspective={tl[0]:.2f}:{tl[1]:.2f}:{tr[0]:.2f}:{tr[1]:.2f}:{bl[0]:.2f}:{bl[1]:.2f}:{br[0]:.2f}:{br[1]:.2f}:sense=destination")
    return "[0:v]" + ",".join(chain) + "[scr];[scr][1:v]overlay=0:0:format=auto"
