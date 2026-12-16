import shutil
from pathlib import Path
import cv2
import numpy as np
from clipper import probe, render, tv

ROOM = Path(__file__).resolve().parent.parent / "tv_mode" / "room" / "vi_tv_background.jpg"


def test_tv_layout_renders_1080x1920_with_audio(synth, tmp_path):
    out = tmp_path / "tv.mp4"
    render.render(synth, out, 26, 5, "tv", cpu=True, caption="Huge six over long on", work_dir=str(tmp_path / "w"))
    i = probe.probe(str(out))
    assert (i["width"], i["height"]) == (1080, 1920) and i["has_audio"]
    assert abs(i["duration"] - 5) < 0.6


def test_room_panel_detected_and_cached(tmp_path):
    p1 = tv.prepare(ROOM, tmp_path)
    x, y, w, h = p1.bbox
    assert (x, w) == (0, 1080) and abs(w / h - 16 / 9) < 0.05          # full-width 16:9 after side extension
    t = (p1.dir / "room_cutout.png").stat().st_mtime_ns
    assert tv.prepare(ROOM, tmp_path).dir == p1.dir and (p1.dir / "room_cutout.png").stat().st_mtime_ns == t   # reused
    other = tmp_path / "room2.jpg"
    img = cv2.imread(str(ROOM)); img[5:9, 5:9] = 255; cv2.imwrite(str(other), img)
    assert tv.prepare(other, tmp_path).dir != p1.dir                    # changed image -> rebuilt


def test_caption_stays_above_screen_and_cutout_is_transparent_on_screen(tmp_path):
    pack = tv.prepare(ROOM, tmp_path)
    assert pack.caption_box[3] < pack.bbox[1]                           # wall strip, never over the gameplay
    ov = cv2.imread(str(tv.overlay_png(pack, tmp_path / "o.png", "Caption text here")), cv2.IMREAD_UNCHANGED)
    x, y, w, h = pack.bbox
    centre = ov[y + h // 2, x + w // 2]
    assert centre[3] < 40                                               # screen shows the gameplay (glare only)
    assert ov[pack.caption_box[1]:pack.caption_box[3], :, 3].min() > 200   # wall is opaque
    inside = ov[y + 4:y + h - 4, :, :3]
    plain = cv2.imread(str(tv.overlay_png(pack, tmp_path / "p.png", "")), cv2.IMREAD_UNCHANGED)
    assert np.array_equal(plain[y + 4:y + h - 4, :, :3], inside)        # caption never touches the screen area


def test_bad_room_falls_back_to_blur_with_warning(synth, tmp_path, capsys):
    out = tmp_path / "fb.mp4"
    render.render(synth, out, 26, 3, "tv", cpu=True, tv_cfg={"room": str(tmp_path / "missing.jpg")}, work_dir=str(tmp_path / "w"))
    assert "falling back to blur" in capsys.readouterr().err
    assert probe.probe(str(out))["height"] == 1920


def test_no_caption_flag_blanks_caption(monkeypatch, tmp_path):
    import argparse
    from clipper import cli, config, output, render as r
    got = []
    monkeypatch.setattr(r, "render", lambda *a, **k: got.append(k["caption"]))
    monkeypatch.setattr(output, "deliver", lambda f, d, n: Path(n))
    cfg = config.load(None); cfg["work_dir"] = str(tmp_path)
    clips = [{"start": 0, "end": 5, "signal_score": .5, "ai": {"description": "Big six"}}]
    for flag in (False, True):
        cli._render_all([dict(clips[0])], lambda c, i: ("x", 0), tmp_path, argparse.Namespace(layout="tv", cpu_encode=True, no_caption=flag), cfg)
    assert got == ["Big six", ""]
