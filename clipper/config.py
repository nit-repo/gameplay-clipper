"""clipper.toml loading with defaults."""
from __future__ import annotations
import copy
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # py3.10
    import tomli as tomllib

DEFAULTS = {
    "output_dir": "clips_out",
    "work_dir": "work",
    "top": 5,
    "min_len": 15.0,
    "max_len": 45.0,
    "min_gap": 20.0,
    "layout": "tv",
    "tv": {"room": "tv_mode/room/vi_tv_background.jpg", "corners": [], "font": "", "captions": True},
    "chunk_minutes": 10.0,
    "cpu_encode": False,
    "require_1080p": False,         # True: skip a clip when no 1080p source can be fetched (instead of using the 720p copy)
    "min_render_height": 1080,
    "player_clients": ["tv", "web_safari", "mweb"],
    "full_download": False,          # True: fetch the whole 1080p video once instead of per-clip sections (more reliable, bigger)
    "cookies_from_browser": "",
    "weights": {"video": 0.6, "audio": 0.4},
    "ranker": {"provider": "", "candidates": 10, "daily_limit": 18, "gemini_model": "gemini-2.5-flash-lite",
               "nvidia_model": "meta/llama-3.2-11b-vision-instruct", "delay_s": 7.0},
}


def _merge(a: dict, b: dict) -> dict:
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict):
            _merge(a[k], v)
        else:
            a[k] = v
    return a


def load(path: str | None = None) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    for p in ([Path(path)] if path else [Path("clipper.toml"), Path.home() / ".clipper.toml"]):
        if p.is_file():
            with open(p, "rb") as f:
                _merge(cfg, tomllib.load(f))
            break
    return cfg
