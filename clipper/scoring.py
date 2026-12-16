"""Normalise, combine, smooth, pick peaks, grow windows, snap, rank."""
from __future__ import annotations
import numpy as np
from scipy.ndimage import uniform_filter1d

BIN_S = 0.5
VIDEO_W = {"motion_diff": .2, "motion_flow": .25, "shake": .2, "scene": .15, "flash": .2}
AUDIO_W = {"rel_loud": .35, "transient": .35, "perc_offbeat": .30}


def robust_norm(x, lo_p=10, hi_p=99):
    x = np.asarray(x, np.float64)
    if not len(x):
        return x
    lo, hi = np.percentile(x, [lo_p, hi_p])
    if hi - lo < 1e-9:
        return np.zeros_like(x)
    return np.clip((x - lo) / (hi - lo), 0, 1)


def smooth(x, seconds=2.5):
    return uniform_filter1d(np.asarray(x, np.float64), max(1, int(round(seconds / BIN_S))), mode="nearest")


def combine(feats, weights=None, smooth_s=2.5, motion_gate=0.25):
    """Return dict with per-bin 'score' (0..1) plus intermediate curves."""
    w = {"video": 0.6, "audio": 0.4, **(weights or {})}
    n = {k: robust_norm(v) for k, v in feats.items() if k != "music_conf"}
    vw = sum(VIDEO_W.values()); aw = sum(AUDIO_W.values())
    video = sum(VIDEO_W[k] * n[k] for k in VIDEO_W) / vw
    audio = sum(AUDIO_W[k] * n[k] for k in AUDIO_W) / aw
    mc = np.clip(smooth(feats["music_conf"], 5.0), 0, 1)
    wa = w["audio"] * (1 - 0.75 * mc)          # lean on video where music is likely
    score = (w["video"] * video + wa * audio) / (w["video"] + wa)
    motion = smooth(0.5 * n["motion_diff"] + 0.5 * n["motion_flow"], smooth_s)
    gate = np.clip(motion / motion_gate, 0, 1)  # static loud cutscenes can't win
    score = smooth(score, smooth_s) * gate
    return {"score": score, "video": smooth(video, smooth_s), "audio": smooth(audio, smooth_s),
            "music_conf": mc, "motion": motion, "wa": wa}


def pick_peaks(score, min_gap=20.0, n=30, min_height=0.05):
    gap = int(min_gap / BIN_S)
    s = np.asarray(score, float).copy()
    peaks = []
    while len(peaks) < n:
        i = int(np.argmax(s))
        if s[i] < min_height:
            break
        peaks.append(i)
        s[max(0, i - gap):i + gap + 1] = -1
    return peaks


def grow_window(score, peak, min_len=15.0, max_len=45.0, pre=3.0, frac=0.4, hold=2.0):
    n = len(score); p = score[peak]; thr = max(frac * p, 1e-6)
    a = peak
    while a > 0 and score[a - 1] >= thr:
        a -= 1
    b = peak; below = 0; hb = int(hold / BIN_S)
    while b < n - 1:
        b += 1
        below = below + 1 if score[b] < thr else 0
        if below >= hb:
            b -= hb
            break
    start = max(0.0, a * BIN_S - pre); end = (b + 1) * BIN_S
    return _clamp(start, end, peak * BIN_S, n * BIN_S, min_len, max_len)


def _clamp(start, end, peak_t, total, lo, hi):
    if end - start > hi:
        start = max(start, peak_t - 0.4 * hi)
        end = start + hi
    if end - start < lo:
        mid = (start + end) / 2
        start, end = mid - lo / 2, mid + lo / 2
    if start < 0:
        start, end = 0.0, min(total, lo if end - start < lo else end - start)
    if end > total:
        end = total; start = max(0.0, min(start, end - lo))
    return start, end


def snap(t, cost, radius=2.0):
    """Move t to the lowest-cost bin (low motion / quiet / scene cut) within +-radius s."""
    i = int(round(t / BIN_S)); r = int(radius / BIN_S)
    lo, hi = max(0, i - r), min(len(cost), i + r + 1)
    return (lo + int(np.argmin(cost[lo:hi]))) * BIN_S


def normalize_hints(raw, limit=100):
    """Clean user hints: [{type:'hint', at|from+to, label}, {type:'skip', from, to}] in video seconds."""
    out = []
    for h in (raw or [])[:limit]:
        try:
            lab = str(h.get("label", "") or "")[:80]
            if h.get("type") == "skip":
                a, b = float(h["from"]), float(h["to"])
                if 0 <= a < b:
                    out.append({"type": "skip", "from": a, "to": b})
            elif h.get("at") is not None:
                if float(h["at"]) >= 0:
                    out.append({"type": "hint", "at": float(h["at"]), "label": lab})
            else:
                a, b = float(h["from"]), float(h["to"])
                if 0 <= a < b:
                    out.append({"type": "hint", "from": a, "to": b, "label": lab})
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return out


def _avoid_skips(s, e, peak_t, zones, lo, total):
    """Trim [s,e] so it does not touch any skip zone, then regrow to `lo` seconds if possible. None if it can't."""
    for a, b in sorted(zones):
        if b <= s or a >= e:
            continue
        if a <= peak_t <= b:
            return None
        if b <= peak_t:
            s = max(s, b)
        else:
            e = min(e, a)
    if e - s < lo:                                   # regrow on whichever side is free
        need = lo - (e - s)
        left = max([b for a, b in zones if b <= s] + [0.0]); right = min([a for a, b in zones if a >= e] + [total])
        g = min(need, s - left); s -= g; need -= g
        g = min(need, right - e); e += g; need -= g
        if need > 1e-6:
            return None
    return s, e


def build_clips(feats, top=5, min_len=15.0, max_len=45.0, min_gap=20.0, weights=None, extra=0, hints=None, only_hints=False, only_skips=False):
    """Pick clips. Hints: points/ranges are always cut (hinted=True), skip zones are never cut, only_hints skips auto picks."""
    c = combine(feats, weights)
    sc = c["score"].copy(); total = len(sc) * BIN_S
    hints = normalize_hints(hints)
    if only_skips:                                    # ignore time/range hints; keep just the skip zones
        hints = [h for h in hints if h["type"] == "skip"]
    zones = [(h["from"], h["to"]) for h in hints if h["type"] == "skip"]
    for a, b in zones:
        sc[int(a / BIN_S):int(np.ceil(b / BIN_S)) + 1] = 0.0       # nothing in a skip zone can win
    n_scene = robust_norm(feats["scene"])
    cost = c["motion"] + 0.5 * robust_norm(feats["rel_loud"]) - 0.6 * n_scene   # quiet, calm, or a cut
    used = []

    def make(s, e, pk, hinted, label=""):
        seg = sc[int(s / BIN_S):int(e / BIN_S) + 1]
        d = {"start": round(float(s), 2), "end": round(float(e), 2), "peak_time": round(pk * BIN_S, 2),
             "peak_score": round(float(sc[pk]), 4), "mean_score": round(float(seg.mean()) if len(seg) else 0.0, 4),
             "signal_score": round(float(sc[pk] * (seg.mean() if len(seg) else 0)), 4),
             "breakdown": {"video": round(float(c["video"][pk]), 3), "audio": round(float(c["audio"][pk]), 3),
                           "music_confidence": round(float(c["music_conf"][pk]), 3), "motion": round(float(c["motion"][pk]), 3)}}
        if hinted:
            d["hinted"] = True
            d["hint_label"] = label
        return d

    hinted = []
    for h in [x for x in hints if x["type"] == "hint"]:
        if "at" in h:
            t = min(h["at"], total - 0.5)
            i0, i1 = int(max(0, t - 4) / BIN_S), int(min(total, t + 4) / BIN_S) + 1
            pk = i0 + int(np.argmax(sc[i0:i1])) if i1 > i0 else int(t / BIN_S)
            if sc[pk] <= 0 and any(a <= t <= b for a, b in zones):
                continue                                              # the hint sits inside a skip zone: skip wins
            s, e = grow_window(sc, pk, min_len, max_len)
            if not s <= t <= e:                                       # keep the hinted moment inside the clip
                s, e = _clamp(t - min_len / 2, t + min_len / 2, t, total, min_len, max_len)
            pk_t = t
        else:
            a, b = max(0.0, h["from"]), min(total, h["to"])
            if b - a > max_len:                                       # long range: best max_len window inside it
                best, w = a, int(max_len / BIN_S)
                cs = np.concatenate([[0], np.cumsum(sc)])
                cand = np.arange(int(a / BIN_S), int((b - max_len) / BIN_S) + 1)
                if len(cand):
                    best = cand[int(np.argmax(cs[cand + w] - cs[cand]))] * BIN_S
                a, b = best, best + max_len
            s, e = _clamp(a, b, (a + b) / 2, total, min_len, max_len)
            i0, i1 = int(s / BIN_S), int(e / BIN_S) + 1
            pk = i0 + int(np.argmax(sc[i0:i1]))
            pk_t = pk * BIN_S
        r = _avoid_skips(s, e, pk_t, zones, min_len, total)
        if r is None or any(r[0] < ue and r[1] > us for us, ue in used):
            continue
        s, e = r
        pk = min(len(sc) - 1, max(0, int(round(pk_t / BIN_S))))
        used.append((s, e)); hinted.append(make(s, e, pk, True, h.get("label", "")))

    auto = []
    if not only_hints:
        for pk in pick_peaks(sc, min_gap, n=(top + extra) * 3):
            s, e = grow_window(sc, pk, min_len, max_len)
            s2, e2 = snap(s, cost), snap(e, cost)
            if min_len <= e2 - s2 <= max_len and s2 < pk * BIN_S < e2:
                s, e = s2, e2
            r = _avoid_skips(s, e, pk * BIN_S, zones, min_len, total)
            if r is None:
                continue
            s, e = r
            if any(s < ue and e > us for us, ue in used):
                continue
            used.append((s, e)); auto.append(make(s, e, pk, False))
    auto.sort(key=lambda x: -x["signal_score"])
    return hinted + auto[:max(0, top + extra - len(hinted))], c


def skip_zones(hints):
    return [(h["from"], h["to"]) for h in normalize_hints(hints) if h["type"] == "skip"]


def select(clips, top):
    """Final cut list: every hinted clip is kept, the rest fill up to `top` by score."""
    key = lambda x: -x.get("final_score", x["signal_score"])
    hinted = [x for x in clips if x.get("hinted")]
    rest = sorted((x for x in clips if not x.get("hinted")), key=key)
    return sorted(hinted + rest[:max(0, top - len(hinted))], key=key)
