"""ffprobe / ffmpeg helpers."""
from __future__ import annotations
import functools
import json
import subprocess


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def probe(path: str) -> dict:
    r = _run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)])
    if r.returncode:
        raise RuntimeError(f"ffprobe failed for {path}: {r.stderr.strip()}")
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    if v is None:
        raise RuntimeError(f"no video stream in {path}")
    num, _, den = v.get("avg_frame_rate", "30/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 30.0
    dur = float(d["format"].get("duration") or v.get("duration") or 0)
    return {"duration": dur, "fps": fps, "width": int(v["width"]), "height": int(v["height"]),
            "has_audio": any(s["codec_type"] == "audio" for s in d["streams"])}


@functools.lru_cache(maxsize=1)
def nvenc_available() -> bool:
    """True if h264_nvenc is listed AND a 1-frame test encode succeeds."""
    r = _run(["ffmpeg", "-hide_banner", "-encoders"])
    if "h264_nvenc" not in r.stdout:
        return False
    t = _run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=256x256:d=0.1",
              "-c:v", "h264_nvenc", "-f", "null", "-"])
    return t.returncode == 0


def has_filter(name: str) -> bool:
    return f" {name} " in _run(["ffmpeg", "-hide_banner", "-filters"]).stdout
