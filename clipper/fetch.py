"""yt-dlp (used as a library): 720p scoring copy, 1080p clip sections."""
from __future__ import annotations
from pathlib import Path

SCORE_FMT = "bv*[height<=720]+ba/b[height<=720]"
RENDER_FMT = "bv*[height<=1080]+ba/b[height<=1080]"


def is_url(s: str) -> bool:
    return s.lower().startswith(("http://", "https://"))


def _opts(cookies_from_browser, **kw):
    o = {"quiet": True, "no_warnings": True, "merge_output_format": "mkv", "noprogress": True,
         "retries": 5, "fragment_retries": 5, "extractor_retries": 3, "socket_timeout": 30, **kw}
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


def _existing(base):
    return next((p for p in Path(str(base)).parent.glob(Path(str(base)).name + ".*") if p.suffix not in (".part", ".ytdl")), None)


def download_section(url, start, end, out_base, cookies_from_browser="", pad=3.0, full_base=None, prefer_full=False):
    """Download only [start-pad, end+pad] at <=1080p. Returns (path, offset) where offset is the
    seconds from the start of the returned file to `start`. Falls back to the full video (offset=start),
    which is downloaded once and reused by later clips. Raises if both fail (the caller decides what then)."""
    import yt_dlp
    from yt_dlp.utils import download_range_func
    s0 = max(0.0, start - pad)
    full = Path(str(full_base)) if full_base else Path(str(out_base) + ".full")
    if (p := _existing(full)):
        return str(p), start
    try:
        if prefer_full:                       # skip the ffmpeg range download: it is the one YouTube most often refuses (403)
            raise RuntimeError("full download requested")
        opts = _opts(cookies_from_browser, format=RENDER_FMT, outtmpl=str(out_base) + ".%(ext)s",
                     download_ranges=download_range_func(None, [(s0, end + pad)]),
                     force_keyframes_at_cuts=True)
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            return ydl.prepare_filename(info), start - s0
    except Exception:
        opts = _opts(cookies_from_browser, format=RENDER_FMT, outtmpl=str(full) + ".%(ext)s")
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            return ydl.prepare_filename(info), start
