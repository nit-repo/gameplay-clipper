"""yt-dlp (used as a library): 720p scoring copy, 1080p clip sections."""
from __future__ import annotations
from pathlib import Path

SCORE_FMT = "bv*[height<=720]+ba/b[height<=720]"
RENDER_FMT = "bv*[height<=1080]+ba/b[height<=1080]"


def is_url(s: str) -> bool:
    return s.lower().startswith(("http://", "https://"))


def _opts(cookies_from_browser, **kw):
    o = {"quiet": True, "no_warnings": True, "merge_output_format": "mkv", "noprogress": True, **kw}
    if cookies_from_browser:
        o["cookiesfrombrowser"] = (cookies_from_browser,)
    return o


def download_scoring(url, work_dir, cookies_from_browser="", progress=print):
    """Returns (path, info) with info = {id, title, duration}."""
    import yt_dlp
    d = Path(work_dir); d.mkdir(parents=True, exist_ok=True)
    opts = _opts(cookies_from_browser, format=SCORE_FMT, outtmpl=str(d / "%(id)s.score.%(ext)s"))
    with yt_dlp.YoutubeDL(opts) as ydl:
        try:
            info = ydl.extract_info(url, download=False)
            existing = list(d.glob(f"{info['id']}.score.*"))
            existing = [p for p in existing if p.suffix not in (".part", ".ytdl")]
            if existing:
                progress("scoring copy already downloaded")
                return str(existing[0]), _meta(info)
            progress("downloading 720p scoring copy")
            info = ydl.extract_info(url, download=True)
        except yt_dlp.utils.DownloadError as e:
            raise RuntimeError(f"yt-dlp failed: {e}. Try `pip install -U yt-dlp`, or "
                               f"--cookies-from-browser for private videos.") from e
        path = ydl.prepare_filename(info)
        if not Path(path).exists():
            path = str(Path(path).with_suffix(".mkv"))
    return path, _meta(info)


def _meta(info):
    return {"id": info["id"], "title": info.get("title") or info["id"], "duration": info.get("duration")}


def download_section(url, start, end, out_base, cookies_from_browser="", pad=3.0):
    """Download only [start-pad, end+pad] at <=1080p. Returns (path, offset) where offset is the
    seconds from the start of the returned file to `start`. Falls back to the full video (offset=start)."""
    import yt_dlp
    from yt_dlp.utils import download_range_func
    s0 = max(0.0, start - pad)
    base = str(out_base)
    try:
        opts = _opts(cookies_from_browser, format=RENDER_FMT, outtmpl=base + ".%(ext)s",
                     download_ranges=download_range_func(None, [(s0, end + pad)]),
                     force_keyframes_at_cuts=True)
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            return ydl.prepare_filename(info), start - s0
    except Exception:
        opts = _opts(cookies_from_browser, format=RENDER_FMT, outtmpl=base + ".full.%(ext)s")
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            return ydl.prepare_filename(info), start
