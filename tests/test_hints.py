import numpy as np
from clipper import scoring
from clipper.chunks import ALL_KEYS

N = 440          # 220 s of 0.5 s bins


def feats(peaks=(100, 160)):
    f = {k: np.zeros(N, np.float32) for k in ALL_KEYS}
    rng = np.random.default_rng(0)
    for k in ("motion_diff", "motion_flow"):
        f[k] += rng.random(N).astype(np.float32) * 0.02
    for t in peaks:
        i = int(t / 0.5)
        for k in ("motion_diff", "motion_flow", "shake", "flash"):
            f[k][i - 4:i + 5] = 1.0
    return f


def build(**kw):
    return scoring.build_clips(feats(), top=kw.pop("top", 5), min_len=8, max_len=30, min_gap=15, **kw)[0]


def has(clips, t):
    return any(c["start"] <= t <= c["end"] for c in clips)


def test_baseline_finds_both_peaks():
    clips = build()
    assert has(clips, 100) and has(clips, 160)


def test_skip_zone_is_never_cut():
    clips = build(hints=[{"type": "skip", "from": 85, "to": 115}])
    assert not has(clips, 100)
    assert all(not (c["start"] < 115 and c["end"] > 85) for c in clips)
    assert has(clips, 160)


def test_hint_is_always_cut_even_in_calm_part():
    clips = build(top=1, hints=[{"type": "hint", "at": 30, "label": "Jason shootout"}])
    assert len(clips) == 1 and clips[0]["hinted"] and clips[0]["hint_label"] == "Jason shootout"
    assert has(clips, 30) and 8 <= clips[0]["end"] - clips[0]["start"] <= 30


def test_hinted_clips_come_first_and_autos_fill_the_rest():
    clips = build(top=3, hints=[{"type": "hint", "at": 30}])
    assert len(clips) == 3 and clips[0].get("hinted") and sum(1 for c in clips if c.get("hinted")) == 1
    assert has(clips, 100) and has(clips, 160)
    assert all(a["end"] <= b["start"] or b["end"] <= a["start"] for i, a in enumerate(clips) for b in clips[i + 1:])


def test_only_hints_cuts_just_the_hints():
    clips = build(only_hints=True, hints=[{"type": "hint", "at": 30}, {"type": "hint", "from": 190, "to": 215}])
    assert len(clips) == 2 and all(c["hinted"] for c in clips)
    assert not has(clips, 100) and not has(clips, 160)


def test_hint_range_is_used_as_the_window():
    c = build(only_hints=True, hints=[{"type": "hint", "from": 20, "to": 45}])[0]
    assert abs(c["start"] - 20) < 1 and abs(c["end"] - 45) < 1


def test_long_range_is_limited_to_max_len():
    c = build(only_hints=True, hints=[{"type": "hint", "from": 10, "to": 150}])[0]
    assert c["end"] - c["start"] <= 30.01 and 10 <= c["start"] and c["end"] <= 150


def test_hint_inside_skip_zone_is_dropped():
    clips = build(only_hints=True, hints=[{"type": "hint", "at": 50}, {"type": "skip", "from": 40, "to": 60}])
    assert clips == []


def test_hint_clip_trimmed_to_avoid_nearby_skip_zone():
    c = build(only_hints=True, hints=[{"type": "hint", "at": 30}, {"type": "skip", "from": 0, "to": 22}])[0]
    assert c["start"] >= 22 and c["end"] - c["start"] >= 8 and has([c], 30)


def test_select_keeps_every_hinted_clip():
    clips = [{"signal_score": .1, "hinted": True}, {"signal_score": .2, "hinted": True}, {"signal_score": .9}, {"signal_score": .8}]
    out = scoring.select(clips, 3)
    assert sum(1 for c in out if c.get("hinted")) == 2 and len(out) == 3 and out[0]["signal_score"] == .9
    assert len(scoring.select(clips, 1)) == 2                          # hints exceed top: all hinted are still kept


def test_normalize_hints_drops_junk():
    raw = [{"type": "hint", "at": "9"}, {"type": "skip", "from": 5, "to": 1}, {"type": "hint", "from": 1, "to": 2, "label": "x" * 200},
           {"nope": 1}, {"type": "hint", "at": -3}]
    out = scoring.normalize_hints(raw)
    assert [h["type"] for h in out] == ["hint", "hint"] and len(out[1]["label"]) == 80


def test_only_skips_ignores_hints_but_keeps_skip_zones():
    clips = build(only_skips=True, hints=[{"type": "hint", "at": 30}, {"type": "skip", "from": 85, "to": 115}])
    assert not any(c.get("hinted") for c in clips) and not has(clips, 30)
    assert not has(clips, 100) and has(clips, 160)


def test_ai_frames_never_come_from_a_skip_zone(monkeypatch):
    from clipper import rankers
    times = []
    class R:
        stdout = b"jpg"
    monkeypatch.setattr(rankers.subprocess, "run", lambda cmd, **k: (times.append(float(cmd[cmd.index("-ss") + 1])), R())[1])
    rankers.sample_frames("x.mp4", 80, 120, n=4, skips=[(85, 105)])      # a clip window that overlaps a zone
    assert times and all(not 85 <= t <= 105 for t in times)
    times.clear(); rankers.sample_frames("x.mp4", 80, 120, n=4)
    assert len(times) == 4
