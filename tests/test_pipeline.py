import json, shutil
import numpy as np
from clipper import chunks, scoring, render, probe, output, rankers
from clipper.rankers import base, gemini


def _top(clips):
    return clips[0]


def test_detector_picks_action_not_loud_song(synth, tmp_path):
    feats, info = chunks.compute(synth, tmp_path, 600, progress=lambda m: None)
    clips, _ = scoring.build_clips(feats, top=3, min_len=8, max_len=30, min_gap=10)
    best = clips[0]
    assert 25 <= best["peak_time"] <= 45, clips
    for c in clips[1:]:
        assert not (45 <= c["peak_time"] <= 65 and c["peak_score"] > best["peak_score"])


def test_chunked_matches_whole_and_resumes(synth, tmp_path):
    whole, _ = chunks.compute(synth, tmp_path / "a", 600, progress=lambda m: None)
    msgs = []
    part, _ = chunks.compute(synth, tmp_path / "b", 30, overlap=10, progress=msgs.append)
    pw = scoring.pick_peaks(scoring.combine(whole)["score"], 10, 1)[0]
    pp = scoring.pick_peaks(scoring.combine(part)["score"], 10, 1)[0]
    assert abs(pw - pp) * 0.5 < 5
    msgs2 = []
    chunks.compute(synth, tmp_path / "b", 30, overlap=10, progress=msgs2.append)
    assert all("cached" in m for m in msgs2)


def test_render_blur_and_crop(synth, tmp_path):
    for layout in ("blur", "crop"):
        out = tmp_path / f"{layout}.mp4"
        render.render(synth, out, 26, 5, layout, cpu=True)
        i = probe.probe(str(out))
        assert (i["width"], i["height"]) == (1080, 1920) and i["has_audio"]
        assert abs(i["duration"] - 5) < 0.6


def test_smart_crop_filter_expression():
    f = render.smart_crop_filter([0.2, 0.5, 0.8], src_w=1920, src_h=1080)
    assert "crop=1080:1920:x=" in f and "clip(t-" in f


def test_deliver_atomic_and_naming(tmp_path):
    f = tmp_path / "x.mp4"; f.write_bytes(b"1")
    d = output.run_folder(tmp_path / "out", "My: Stream!", "2026-01-01")
    p = output.deliver(f, d, output.clip_name(1, 0.874, "Big crash!"))
    assert p.name == "01_score87_Big_crash.mp4" and p.exists() and not f.exists()
    assert [x.name for x in d.iterdir()] == [p.name]


class _R:
    def __init__(self, code, js=None): self.status_code, self._j = code, js
    def json(self): return self._j


def test_gemini_ranker_mocked(monkeypatch):
    import requests
    ok = {"candidates": [{"content": {"parts": [{"text": '{"score": 8, "description": "shootout"}'}]}}]}
    seq = iter([_R(429), _R(200, ok)])
    monkeypatch.setattr(requests, "post", lambda *a, **k: next(seq))
    r = gemini.GeminiRanker(api_key="k", sleep=lambda s: None)
    assert r.rank([b"x"]) == {"score": 8.0, "description": "shootout"}


def test_ranker_failure_does_not_break(monkeypatch, tmp_path):
    import requests
    monkeypatch.setattr(requests, "post", lambda *a, **k: _R(429))
    r = gemini.GeminiRanker(api_key="k", sleep=lambda s: None)
    assert r.rank([b"x"]) is None
    clips = [{"start": 1, "end": 5, "signal_score": 0.5}]
    monkeypatch.setattr(rankers, "sample_frames", lambda *a, **k: [b"x"])
    out = rankers.apply(clips, r, "x.mp4", sleep=lambda s: None, progress=lambda m: None)
    assert out[0]["final_score"] == 1.0 and out[0]["ai"] is None   # AI failed: full normalised signal score


def test_blend_is_normalised_and_reorders(monkeypatch):
    class R:
        def rank(self, frames):
            return {"score": 10, "description": "boom"} if frames == [b"b"] else {"score": 1, "description": "calm"}
    clips = [{"start": 0, "end": 5, "signal_score": 0.10, "id": "a"}, {"start": 9, "end": 14, "signal_score": 0.08, "id": "b"}]
    monkeypatch.setattr(rankers, "sample_frames", lambda s, a, b, *k, **kw: [b"b"] if a == 9 else [b"a"])
    out = rankers.apply(clips, R(), "x", sleep=lambda s: None, progress=lambda m: None)
    assert out[0]["id"] == "b" and out[0]["final_score"] <= 1.0


def test_budget_and_circuit_breaker(tmp_path, monkeypatch):
    import datetime as dt
    from clipper.rankers.budget import DailyBudget
    t = [dt.datetime(2026, 1, 1, 12, tzinfo=dt.timezone.utc)]
    b = DailyBudget(tmp_path / "u.json", 2, now=lambda: t[0])
    assert b.take() and b.take() and not b.take() and b.left() == 0
    t[0] += dt.timedelta(days=1)
    assert b.left() == 2                                  # new day resets
    class Fail:
        calls = 0
        def rank(self, f): Fail.calls += 1; return None
    monkeypatch.setattr(rankers, "sample_frames", lambda *a, **k: [b"x"])
    clips = [{"start": i, "end": i + 5, "signal_score": .1} for i in range(5)]
    rankers.apply(clips, Fail(), "x", sleep=lambda s: None, progress=lambda m: None)
    assert Fail.calls == 2                                # stops after 2 consecutive failures
    assert all("final_score" in c for c in clips)


def test_ai_failure_reason_is_reported_and_fatal_errors_stop_at_once(monkeypatch):
    import requests
    class Resp:
        status_code = 404
        text = ""
        def json(self): return {"error": {"message": "models/gemini-x is not found for API version v1beta"}}
    monkeypatch.setattr(requests, "post", lambda *a, **k: Resp())
    monkeypatch.setattr(rankers, "sample_frames", lambda *a, **k: [b"x"])
    r = gemini.GeminiRanker(api_key="k", sleep=lambda s: None)
    logs = []
    clips = [{"start": i, "end": i + 5, "signal_score": .5} for i in range(4)]
    rankers.apply(clips, r, "x.mp4", sleep=lambda s: None, progress=logs.append)
    text = "\n".join(logs)
    assert "HTTP 404" in text and "is not found" in text and "stopping AI ranking" in text
    assert sum("failed on clip" in l for l in logs) == 1                  # stopped after the first, not the second
    assert all(c["final_score"] == 1.0 for c in clips)
