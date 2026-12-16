import sys
import types
from pathlib import Path
import pytest
from clipper import cli, fetch


class World:
    """Fake yt_dlp: `plan` maps (mode, client) -> height produced, or an Exception to raise."""
    def __init__(self, tmp, plan):
        self.tmp, self.plan, self.calls, self.heights = tmp, plan, [], {}
        w = self
        class YDL:
            def __init__(s, opts): s.o = opts
            def __enter__(s): return s
            def __exit__(s, *a): return False
            def extract_info(s, url, download=True):
                mode = "section" if "download_ranges" in s.o else "full"
                client = (s.o.get("extractor_args") or {}).get("youtube", {}).get("player_client", [None])[0]
                w.calls.append((mode, client)); r = w.plan.get((mode, client), RuntimeError("HTTP Error 403: Forbidden"))
                if isinstance(r, Exception): raise r
                p = Path(s.o["outtmpl"].replace(".%(ext)s", ".mkv")); p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(b"x"); w.heights[str(p)] = r
                return {"requested_downloads": [{"filepath": str(p)}]}
        fake = types.ModuleType("yt_dlp"); fake.YoutubeDL = YDL
        utils = types.ModuleType("yt_dlp.utils"); utils.download_range_func = lambda *a: "r"; fake.utils = utils
        self.mods = {"yt_dlp": fake, "yt_dlp.utils": utils}


@pytest.fixture
def world(monkeypatch, tmp_path):
    def make(plan):
        w = World(tmp_path, plan)
        for k, v in w.mods.items(): monkeypatch.setitem(sys.modules, k, v)
        monkeypatch.setattr(fetch, "probe_size", lambda p: (int(w.heights[str(p)] * 16 / 9), w.heights[str(p)]))
        return w
    return make


def F(tmp, **kw): return fetch.Fetcher("https://x.y/v", tmp / "sec", "vid", log=lambda m: None, **kw)


def test_section_ok_no_escalation(world, tmp_path):
    w = world({("section", None): 1080}); path, off = F(tmp_path).get(100, 120, 1)
    assert w.calls == [("section", None)] and off == 3


def test_full_download_only_after_section_fails_and_is_reused(world, tmp_path):
    w = world({("full", None): 1080}); f = F(tmp_path)
    a = f.get(100, 120, 1); b = f.get(200, 220, 2)
    assert w.calls == [("section", None), ("full", None)]          # section tried once, full downloaded once
    assert a[0] == b[0] and a[1] == 100 and b[1] == 200


def test_other_player_clients_tried_next(world, tmp_path):
    w = world({("full", "tv"): 1080}); path, off = F(tmp_path).get(10, 30, 1)
    assert w.calls == [("section", None), ("full", None), ("full", "tv")] and path.endswith("vid_full.mkv")


def test_low_resolution_result_counts_as_failure(world, tmp_path):
    w = world({("section", None): 720, ("full", None): 1080}); path, _ = F(tmp_path).get(10, 30, 1)
    assert w.calls == [("section", None), ("full", None)] and w.heights[path] == 1080


def test_everything_fails_raises_with_reasons(world, tmp_path):
    world({})
    with pytest.raises(fetch.SourceUnavailable) as e: F(tmp_path).get(10, 30, 1)
    assert "403" in str(e.value) and "full/tv" in str(e.value)


def test_not_offered_fails_fast_without_downloading(world, tmp_path):
    w = world({("section", None): 1080})
    with pytest.raises(fetch.SourceUnavailable, match="only offers up to 720p"): F(tmp_path, max_offered=720).get(10, 30, 1)
    assert w.calls == []


def test_prefer_full_skips_sections(world, tmp_path):
    w = world({("full", None): 1080}); F(tmp_path, prefer_full=True).get(10, 30, 1)
    assert w.calls == [("full", None)]


def _clips(): return [{"start": 1.0, "end": 9.0, "signal_score": .5}]


def test_fallback_to_720_copy_is_flagged(monkeypatch, tmp_path, capsys):
    class Boom:
        def get(self, *a): raise fetch.SourceUnavailable("section/None: 403")
    c = _clips()[0]
    assert cli.make_source(Boom(), "score.mkv", False)(c, 1) == ("score.mkv", 1.0) and c["fallback"] is True
    assert "using the 720p copy" in capsys.readouterr().err


def test_require_1080p_skips_the_clip_and_fails_job_if_none(monkeypatch, tmp_path):
    import argparse
    from clipper import config
    class Boom:
        def get(self, *a): raise fetch.SourceUnavailable("only 720p")
    cfg = config.load(None); cfg["work_dir"] = str(tmp_path)
    clips = _clips()
    with pytest.raises(RuntimeError, match="no clips were rendered"):
        cli._render_all(clips, cli.make_source(Boom(), "s.mkv", True), tmp_path, argparse.Namespace(layout="blur", cpu_encode=True), cfg)
    assert "1080p not available" in clips[0]["error"] and "file" not in clips[0]
