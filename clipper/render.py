"""ffmpeg vertical (1080x1920) rendering."""
from __future__ import annotations
import subprocess
import numpy as np
import sys
from pathlib import Path
from . import probe, video_feats, tv

W, H = 1080, 1920
BLUR = ("[0:v]split[a][b];[a]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
        "boxblur=20:2[bg];[b]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2")
CROP = "[0:v]scale=-2:1920,crop=1080:1920"


def smart_crop_filter(track, step=1.0, src_w=1920, src_h=1080):
    """Crop 9:16 window following a smoothed motion centroid; piecewise-linear x(t) via clip() terms."""
    out_w = src_w * 1920 / src_h
    t = np.asarray(track, float)
    if len(t) > 2:
        k = np.ones(3) / 3
        t = np.convolve(np.pad(t, 1, mode="edge"), k, "valid")
    x = np.clip(t * out_w - 540, 0, out_w - 1080)
    expr = f"{x[0]:.1f}" + "".join(
        f"+({x[i + 1] - x[i]:.2f})*clip(t-{i * step:g},0,{step:g})" for i in range(len(x) - 1))
    return f"[0:v]scale=-2:1920,crop=1080:1920:x='{expr}':y=0"


def build_cmd(src, out, start, dur, layout="blur", cpu=False, fade=0.3, has_audio=True, vf=None, extra_inputs=()):
    enc = ["-c:v", "libx264", "-preset", "fast", "-crf", "20"] if (cpu or not probe.nvenc_available()) \
        else ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "21", "-b:v", "0"]
    graph = vf or (CROP if layout == "crop" else BLUR)
    cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-i", str(src)]
    for png in extra_inputs:                      # looped still inputs go before -t so -t limits the output
        cmd += ["-loop", "1", "-framerate", "30", "-i", str(png)]
    cmd += ["-t", f"{dur:.3f}", "-filter_complex", graph + "[v]", "-map", "[v]"]
    if has_audio:
        cmd += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k",
                "-af", f"afade=t=in:d={fade},afade=t=out:st={max(dur - fade, 0):.3f}:d={fade}"]
    return cmd + enc + ["-pix_fmt", "yuv420p", "-r", "30", "-movflags", "+faststart", str(out)]


def _project_path(p) -> Path:
    p = Path(p)
    return p if p.is_absolute() or p.exists() else Path(__file__).resolve().parent.parent / p


def render(src, out, start, dur, layout="blur", cpu=False, fade=0.3, caption="", tv_cfg=None, work_dir="work"):
    info = probe.probe(src)
    vf, extra = None, ()
    if layout == "tv":
        c = tv_cfg or {}
        try:
            pack = tv.prepare(_project_path(c.get("room", "tv_mode/room/vi_tv_background.jpg")), work_dir, c.get("corners") or None)
            ov = Path(out).with_suffix(".overlay.png")
            tv.overlay_png(pack, ov, caption, c.get("font", ""))
            vf, extra = tv.graph(pack, tv.trim_crop(src, start, dur)), (ov,)
        except Exception as e:                    # room unusable: never fail the clip
            print(f"[render] warning: TV room unusable ({e}); falling back to blur", file=sys.stderr)
            layout = "blur"
    elif layout == "smart":
        track = video_feats.motion_centroid_track(src, start, dur)
        vf = smart_crop_filter(track, src_w=info["width"], src_h=info["height"])
    args = (src, out, start, dur, layout)
    cmd = build_cmd(*args, cpu, fade, info["has_audio"], vf, extra)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode and "nvenc" in " ".join(cmd) and not cpu:   # NVENC failed at runtime: retry on CPU
        r = subprocess.run(build_cmd(*args, True, fade, info["has_audio"], vf, extra), capture_output=True, text=True)
    for png in extra:
        Path(png).unlink(missing_ok=True)
    if r.returncode:
        raise RuntimeError(f"ffmpeg render failed: {r.stderr[-500:]}")
    return out
