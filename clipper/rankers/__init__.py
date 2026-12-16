"""Optional AI ranking of candidate clips only (never the whole video)."""
from __future__ import annotations
import subprocess
import time
from .base import Ranker
from .budget import DailyBudget  # noqa: F401


def make(provider: str, cfg: dict) -> Ranker:
    if provider == "gemini":
        from .gemini import GeminiRanker
        return GeminiRanker(cfg.get("gemini_model", "gemini-2.5-flash-lite"))
    if provider == "nvidia":
        from .nvidia import NvidiaRanker
        return NvidiaRanker(cfg.get("nvidia_model", "meta/llama-3.2-11b-vision-instruct"))
    raise ValueError(f"unknown ranker {provider!r}")


def sample_frames(path, start, end, n=4, width=512, skips=()) -> list[bytes]:
    """Frames for the AI. Times inside a skip zone are never sampled."""
    out = []
    for i in range(n):
        t = start + (end - start) * (i + 0.5) / n
        if any(a <= t <= b for a, b in skips):
            continue
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
                            "-vf", f"scale={width}:-2", "-f", "mjpeg", "-"], capture_output=True)
        if r.stdout:
            out.append(r.stdout)
    return out


def apply(clips, ranker: Ranker, source, delay_s=7.0, sleep=time.sleep, progress=print, budget=None, max_fail=2, skips=()):
    """Blend final = 0.7*signal + 0.3*AI. Failures leave a clip's signal score untouched."""
    top = max((c["signal_score"] for c in clips), default=0) or 1.0   # 0..1 so it blends with the 1-10 AI score
    fails = 0
    for i, c in enumerate(clips):
        res = None
        if fails >= max_fail:                       # likely a daily/hard limit: stop burning quota
            pass                                         # already reported above
        elif budget is not None and not budget.take():
            progress("AI ranking stopped (daily request budget used)")
            fails = max_fail
        else:
            progress(f"AI ranking {i + 1}/{len(clips)}")
            try:
                frames = sample_frames(source, c["start"], c["end"], skips=skips)
                res = ranker.rank(frames) if frames else None
            except Exception:
                res = None
            fails = 0 if res else fails + 1
            err = getattr(ranker, "info", {}) or {}
            if not res and err.get("error"):
                progress(f"[rank] {ranker.name} failed on clip {i + 1}: {err['error']}")
                if err.get("fatal"):                       # wrong model/key/request: more tries cannot help
                    fails = max_fail
                    progress(f"[rank] stopping AI ranking: fix the {ranker.name} key or model name, then run again")
        c["ai"] = res
        c["final_score"] = round(0.7 * c["signal_score"] / top + 0.3 * res["score"] / 10, 4) if res \
            else round(c["signal_score"] / top, 4)
        if res is not None and i < len(clips) - 1:   # pace only after real API calls
            sleep(delay_s)
    ok = sum(1 for c in clips if c.get("ai"))
    progress(f"[rank] {ok}/{len(clips)} clips scored by AI" + ("" if ok == len(clips) else " (rest rate-limited or failed; signal score used)"))
    clips.sort(key=lambda x: -x["final_score"])
    return clips
