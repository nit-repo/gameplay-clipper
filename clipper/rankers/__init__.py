"""Optional AI ranking of candidate clips only (never the whole video)."""
from __future__ import annotations
import subprocess
import time
from .base import Ranker


def make(provider: str, cfg: dict) -> Ranker:
    if provider == "gemini":
        from .gemini import GeminiRanker
        return GeminiRanker(cfg.get("gemini_model", "gemini-flash-lite-latest"))
    if provider == "nvidia":
        from .nvidia import NvidiaRanker
        return NvidiaRanker(cfg.get("nvidia_model", "meta/llama-3.2-11b-vision-instruct"))
    raise ValueError(f"unknown ranker {provider!r}")


def sample_frames(path, start, end, n=4, width=512) -> list[bytes]:
    out = []
    for i in range(n):
        t = start + (end - start) * (i + 0.5) / n
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
                            "-vf", f"scale={width}:-2", "-f", "mjpeg", "-"], capture_output=True)
        if r.stdout:
            out.append(r.stdout)
    return out


def apply(clips, ranker: Ranker, source, delay_s=4.0, sleep=time.sleep, progress=print):
    """Blend final = 0.7*signal + 0.3*AI. Failures leave a clip's signal score untouched."""
    top = max((c["signal_score"] for c in clips), default=0) or 1.0   # 0..1 so it blends with the 1-10 AI score
    for i, c in enumerate(clips):
        progress(f"AI ranking {i + 1}/{len(clips)}")
        res = None
        try:
            frames = sample_frames(source, c["start"], c["end"])
            res = ranker.rank(frames) if frames else None
        except Exception:
            res = None
        c["ai"] = res
        c["final_score"] = round(0.7 * c["signal_score"] / top + 0.3 * res["score"] / 10, 4) if res \
            else round(c["signal_score"] / top, 4)
        if i < len(clips) - 1:
            sleep(delay_s)
    ok = sum(1 for c in clips if c.get("ai"))
    progress(f"[rank] {ok}/{len(clips)} clips scored by AI" + ("" if ok == len(clips) else " (rest rate-limited or failed; signal score used)"))
    clips.sort(key=lambda x: -x["final_score"])
    return clips
