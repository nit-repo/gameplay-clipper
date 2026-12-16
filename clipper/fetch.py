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


CLIENT_FALLBACKS = ["tv", "web_safari", "mweb"]      # yt-dlp YouTube player clients tried after the default one


class SourceUnavailable(RuntimeError):
    """No strategy produced a source of the required height."""


def probe_size(path):
    from . import probe
    i = probe.probe(str(path))
    return i["width"], i["height"]


def meets_height(path, min_height=1080):
    """(ok, height). Ultra-wide 1080p (e.g. 2560x1080) and 1920-wide cropped video count as 1080p."""
    w, h = probe_size(path)
    return (h >= min_height or w >= round(min_height * 16 / 9)), h


def available_height(url, cookies_from_browser=""):
    """Tallest video format YouTube offers right now, or None if it can't be told."""
    try:
        import yt_dlp
        with yt_dlp.YoutubeDL(_opts(cookies_from_browser, skip_download=True)) as ydl:
            info = ydl.extract_info(url, download=False)
        hs = [f["height"] for f in info.get("formats") or [] if f.get("height") and f.get("vcodec") not in (None, "none")]
        return max(hs) if hs else None
    except Exception:
        return None


def _existing(base):
    return next((p for p in Path(str(base)).parent.glob(Path(str(base)).name + ".*") if p.suffix not in (".part", ".ytdl")), None)


def _filepath(ydl, info):
    for d in info.get("requested_downloads") or []:
        fp = d.get("filepath") or d.get("_filename")
        if fp and Path(fp).exists():
            return fp
    fp = ydl.prepare_filename(info)
    return fp if Path(fp).exists() else str(Path(fp).with_suffix(".mkv"))


class Fetcher:
    """Gets a source of at least `min_height` for each clip, escalating only when needed:
    section download -> full video (once, only after a section fails) -> full video with other player clients.
    Every file is checked with ffprobe; a too-small file counts as a failure."""

    def __init__(self, url, folder, vid, cookies="", min_height=1080, clients=None, prefer_full=False, max_offered=None, log=print):
        self.url, self.folder, self.vid, self.cookies = url, Path(folder), vid, cookies
        self.min_height, self.clients = min_height, list(CLIENT_FALLBACKS if clients is None else clients)
        self.prefer_full, self.max_offered, self.log = prefer_full, max_offered, log
        self.range_broken = False

    def _download(self, mode, client, start, end, i, pad=3.0):
        import yt_dlp
        from yt_dlp.utils import download_range_func
        kw = {"format": "bv*+ba/b", "format_sort": ["res:1080", "vcodec:h264"]}     # best up to 1080p, h264 preferred
        if client:
            kw["extractor_args"] = {"youtube": {"player_client": [client]}}
        if mode == "section":
            s0 = max(0.0, start - pad)
            kw.update(outtmpl=str(self.folder / f"{self.vid}_{i:02d}") + ".%(ext)s",
                      download_ranges=download_range_func(None, [(s0, end + pad)]), force_keyframes_at_cuts=True)
            offset = start - s0
        else:
            kw["outtmpl"] = str(self.folder / f"{self.vid}_full") + ".%(ext)s"
            offset = start
        with yt_dlp.YoutubeDL(_opts(self.cookies, **kw)) as ydl:
            return _filepath(ydl, ydl.extract_info(self.url, download=True)), offset

    def get(self, start, end, i):
        """Returns (path, offset_seconds_to_start). Raises SourceUnavailable if no strategy reaches min_height."""
        self.folder.mkdir(parents=True, exist_ok=True)
        if self.max_offered is not None and self.max_offered < self.min_height:
            raise SourceUnavailable(f"YouTube only offers up to {self.max_offered}p for this video")
        full = _existing(self.folder / f"{self.vid}_full")
        if full:
            ok, _ = meets_height(full, self.min_height)
            if ok:
                return str(full), start
            Path(full).unlink(missing_ok=True)
        plan = []
        if not (self.prefer_full or self.range_broken):
            plan.append(("section", None))
        plan += [("full", None)] + [("full", c) for c in self.clients]
        errors, prev = [], None
        for mode, client in plan:
            if prev:
                self.log(f"[fetch] {prev} failed; trying {'the full 1080p video' if mode == 'full' else 'a section'}"
                         + (f" with player client '{client}'" if client else "") + " (one download, reused for all clips)" * (mode == "full"))
            label = mode + (f"/{client}" if client else "")
            try:
                path, off = self._download(mode, client, start, end, i)
                ok, h = meets_height(path, self.min_height)
                if ok:
                    return path, off
                Path(path).unlink(missing_ok=True)
                errors.append(f"{label}: got {h}p")
            except Exception as e:
                errors.append(f"{label}: {str(e)[:80]}")
            if mode == "section":
                self.range_broken = True                      # don't retry sections for the other clips
            prev = label
        raise SourceUnavailable("; ".join(errors))
