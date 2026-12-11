"""Music-proof video signals on a 0.5 s timeline (CPU, low-res)."""
from __future__ import annotations
import subprocess
import numpy as np
import cv2
from . import probe

BIN_S = 0.5
FPS = 5
WIDTH = 320
VIDEO_KEYS = ("motion_diff", "motion_flow", "shake", "scene", "flash")


def _frames(path, start, dur, w, h, fps=FPS):
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start}", "-t", f"{dur}", "-i", str(path), "-an",
           "-vf", f"fps={fps},scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    n = w * h
    try:
        while True:
            buf = p.stdout.read(n)
            if len(buf) < n:
                break
            yield np.frombuffer(buf, np.uint8).reshape(h, w)
    finally:
        p.stdout.close()
        p.kill()
        p.wait()


def _size(path):
    i = probe.probe(path)
    return WIDTH, max(2, int(round(WIDTH * i["height"] / i["width"] / 2)) * 2)


def extract(path, start, dur, nbins=None) -> dict:
    """Per-bin features for [start, start+dur). Returns dict of float32 arrays."""
    w, h = _size(path)
    nbins = nbins or int(np.ceil(dur / BIN_S))
    out = {k: np.zeros(nbins, np.float32) for k in VIDEO_KEYS}
    cnt = np.zeros(nbins, np.float32)
    prev = prev_hist = prev_mean = prev_bright = prev_vec = None
    for i, g in enumerate(_frames(path, start, dur, w, h)):
        b = min(int(i / FPS / BIN_S), nbins - 1)
        mean = float(g.mean())
        bright = float((g > 240).mean())
        hist = cv2.calcHist([g], [0], None, [32], [0, 256]).ravel()
        hist /= hist.sum()
        if prev is not None:
            out["motion_diff"][b] += float(np.abs(g.astype(np.int16) - prev).mean())
            flow = cv2.calcOpticalFlowFarneback(prev, g, None, 0.5, 2, 15, 2, 5, 1.1, 0)
            mag = np.sqrt(flow[..., 0] ** 2 + flow[..., 1] ** 2)
            vec = flow.reshape(-1, 2).mean(0)
            out["motion_flow"][b] += float(mag.mean())
            out["shake"][b] += float(np.hypot(*(vec - prev_vec)))
            out["scene"][b] = max(out["scene"][b], float(np.abs(hist - prev_hist).sum() / 2))
            out["flash"][b] = max(out["flash"][b], max(0.0, (mean - prev_mean) / 255) * 4
                                  + max(0.0, bright - prev_bright))
            cnt[b] += 1
            prev_vec = vec
        else:
            prev_vec = np.zeros(2)
        prev, prev_hist, prev_mean, prev_bright = g, hist, mean, bright
    c = np.maximum(cnt, 1)
    for k in ("motion_diff", "motion_flow", "shake"):
        out[k] /= c
    return out


def motion_centroid_track(path, start, dur, step=1.0) -> np.ndarray:
    """Horizontal motion centroid (0..1) per `step` seconds, for smart-crop."""
    w, h = _size(path)
    per = max(1, int(round(step * FPS)))
    cols, prev, acc = [], None, np.zeros(w)
    for i, g in enumerate(_frames(path, start, dur, w, h)):
        if prev is not None:
            acc += np.abs(g.astype(np.int16) - prev).sum(0)
        prev = g.astype(np.int16)
        if (i + 1) % per == 0:
            cols.append(acc.copy()); acc[:] = 0
    cols.append(acc)
    xs = np.arange(w) / max(w - 1, 1)
    out = [float((c * xs).sum() / c.sum()) if c.sum() > 0 else 0.5 for c in cols]
    return np.array(out, float)
