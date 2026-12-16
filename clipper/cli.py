from __future__ import annotations
import argparse
import json
import sys
import tempfile
from pathlib import Path
from . import config, fetch, chunks, scoring, render, output, report, rankers, probe


def _weights(s):
    return {k: float(v) for k, v in (p.split("=") for p in s.split(","))} if s else None


def _analyze(src, cfg, args, meta_extra=None):
    feats, info = chunks.compute(src, cfg["work_dir"], float(args.chunk_minutes or cfg["chunk_minutes"]) * 60,
                                 vid=(meta_extra or {}).get("id"), progress=lambda m: print(f"[analyze] {m}"))
    extra = max(0, int(cfg["ranker"]["candidates"]) - args.top) if args.ai_rank else 0
    hints = scoring.normalize_hints(json.loads(Path(args.hints_file).read_text())) if getattr(args, "hints_file", None) else []
    if args.only_hints and not any(h["type"] == "hint" for h in hints):
        raise RuntimeError("--only-hints needs at least one hint (a time or a range)")
    if args.only_hints and args.only_skips:
        raise RuntimeError("choose either --only-hints or --only-skips, not both")
    if args.only_skips and not any(h["type"] == "skip" for h in hints):
        raise RuntimeError("--only-skips needs at least one skip zone")
    args.skips = scoring.skip_zones(hints)
    clips, curves = scoring.build_clips(feats, args.top, args.min, args.max, cfg["min_gap"], _weights(args.weights), extra,
                                        hints=hints, only_hints=args.only_hints, only_skips=args.only_skips)
    meta = {"source": str(src), "duration": info["duration"], **(meta_extra or {})}
    return clips, curves, meta


def _args(p):
    p.add_argument("--top", type=int); p.add_argument("--min", type=float); p.add_argument("--max", type=float)
    p.add_argument("--layout", choices=["tv", "blur", "crop", "smart"]); p.add_argument("--out")
    p.add_argument("--ai-rank", nargs="?", const="gemini", choices=["gemini", "nvidia"])
    p.add_argument("--cookies-from-browser"); p.add_argument("--chunk-minutes", type=float)
    p.add_argument("--weights"); p.add_argument("--hints-file", help="JSON list of hints (times, ranges, skip zones)"); p.add_argument("--only-hints", action="store_true"); p.add_argument("--only-skips", action="store_true", help="ignore time hints; find the action everywhere except the skip zones"); p.add_argument("--require-1080p", action="store_true", help="skip a clip instead of using the 720p copy when no 1080p source can be fetched"); p.add_argument("--full-download", action="store_true", help="download the whole 1080p video once instead of per-clip sections"); p.add_argument("--no-caption", action="store_true", help="no caption on the wall above the TV"); p.add_argument("--cpu-encode", action="store_true"); p.add_argument("--config")


def _fill(args, cfg):
    for k, ck in (("top", "top"), ("min", "min_len"), ("max", "max_len"), ("layout", "layout"), ("out", "output_dir"),
                  ("cookies_from_browser", "cookies_from_browser")):
        if getattr(args, k, None) in (None, ""):
            setattr(args, k, cfg[ck])
    args.cpu_encode = args.cpu_encode or cfg["cpu_encode"]
    if not args.ai_rank and cfg["ranker"]["provider"]:
        args.ai_rank = cfg["ranker"]["provider"]


class ClipSkipped(Exception):
    pass


def _render_all(clips, get_source, folder, args, cfg):
    Path(cfg["work_dir"]).mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(dir=cfg["work_dir"], prefix="render_"))
    heights = {}
    for i, c in enumerate(clips, 1):
        print(f"[render] {i}/{len(clips)}")
        try:
            src, off = get_source(c, i)
        except ClipSkipped as e:
            c["error"] = str(e)
            print(f"[render] clip {i} skipped: {e}", file=sys.stderr)
            continue
        if src not in heights:
            try:
                heights[src] = probe.probe(str(src))["height"]
            except Exception:
                heights[src] = None
        c["source_height"] = heights[src]
        if heights[src]:
            print(f"[render] clip {i}: source {heights[src]}p" + ("" if heights[src] >= 1000 else " (below 1080p)"))
        local = tmp / f"{i:02d}.mp4"
        cap = ((c.get("ai") or {}).get("description") or c.get("hint_label", "")) if cfg["tv"].get("captions", True) and not getattr(args, "no_caption", False) else ""
        render.render(src, local, off, c["end"] - c["start"], args.layout, args.cpu_encode, caption=cap,
                      tv_cfg=cfg["tv"], work_dir=cfg["work_dir"])
        score = c.get("final_score", c["signal_score"])
        c["file"] = output.deliver(local, folder, output.clip_name(i, score, (c.get("ai") or {}).get("description") or c.get("hint_label", ""))).name
    if clips and not any(c.get("file") for c in clips):
        raise RuntimeError("no clips were rendered: " + "; ".join(sorted({c.get("error", "?") for c in clips}))[:300])


def make_source(fetcher, scoring_copy, require_1080p):
    """Source chooser for URL jobs: a 1080p source via the Fetcher; if that is impossible either skip the clip (strict) or use
    the 720p scoring copy with a loud warning."""
    def source(c, i):
        try:
            return fetcher.get(c["start"], c["end"], i)
        except fetch.SourceUnavailable as e:
            if require_1080p:
                raise ClipSkipped(f"1080p not available ({e})")
            c["fallback"] = True
            print(f"[render] warning: no 1080p source for clip {i} ({str(e)[:140]}); using the 720p copy", file=sys.stderr)
            return scoring_copy, c["start"]
    return source


def cmd_analyze(a):
    cfg = config.load(a.config); _fill(a, cfg)
    clips, curves, meta = _analyze(a.input, cfg, a)
    base = Path(a.input).with_suffix("")
    report.write_scores(f"{base}.scores.json", meta, curves, clips)
    report.timeline_png(f"{base}.timeline.png", curves, clips)
    print(f"[done] {len(clips)} candidate clips -> {base}.scores.json")


def cmd_cut(a):
    cfg = config.load(a.config); _fill(a, cfg)
    d = json.loads(Path(a.from_scores).read_text())
    clips = d["clips"][:a.top]
    folder = output.run_folder(a.out, Path(a.input).stem)
    _render_all(clips, lambda c, i: (a.input, c["start"]), folder, a, cfg)
    report.write_report(folder / "report.json", d["meta"], clips)
    print(f"[done] {folder}")


def cmd_run(a):
    cfg = config.load(a.config); _fill(a, cfg)
    work = Path(cfg["work_dir"])
    meta_extra, offered = {}, None
    if fetch.is_url(a.target):
        print("[fetch] downloading")
        src, m = fetch.download_scoring(a.target, work / "dl", a.cookies_from_browser, lambda s: print(f"[fetch] {s}"))
        meta_extra = {**m, "url": a.target}
        title = m["title"]
        offered = fetch.available_height(a.target, a.cookies_from_browser)
        need = cfg["min_render_height"]
        print(f"[fetch] YouTube offers up to {offered}p" if offered else "[fetch] could not tell which resolutions YouTube offers")
        if offered and offered < need:
            if a.require_1080p or cfg["require_1080p"]:
                raise RuntimeError(f"only {offered}p is offered for this video and Require 1080p is on. "
                                   "Turn it off to render from it, or try again once YouTube finishes processing the HD version.")
            print(f"[fetch] warning: only {offered}p is offered; clips will be {offered}p at best", file=sys.stderr)
        meta_extra["offered_height"] = offered
    else:
        src, title = a.target, Path(a.target).stem
        meta_extra = {"id": chunks.video_id(src)}
    clips, curves, meta = _analyze(src, cfg, a, meta_extra)
    req = a.require_1080p or cfg["require_1080p"]
    if fetch.is_url(a.target):
        fetcher = fetch.Fetcher(a.target, work / "sections", meta_extra["id"], a.cookies_from_browser, cfg["min_render_height"],
                                cfg["player_clients"], a.full_download or cfg["full_download"], offered, lambda m: print(m))
    if a.ai_rank:
        try:
            r = rankers.make(a.ai_rank, cfg["ranker"])
            clips = rankers.apply(clips, r, src, cfg["ranker"]["delay_s"], skips=getattr(a, "skips", ()),
                                  budget=rankers.DailyBudget(Path(cfg["work_dir"]) / "gemini_usage.json", cfg["ranker"]["daily_limit"]) if a.ai_rank == "gemini" else None)
        except Exception as e:          # the tool must still finish without AI
            print(f"[rank] skipped: {e}")
    clips = scoring.select(clips, a.top)
    folder = output.run_folder(a.out, title)

    if fetch.is_url(a.target):
        source = make_source(fetcher, src, req)
    else:
        source = lambda c, i: (src, c["start"])
    _render_all(clips, source, folder, a, cfg)
    report.write_report(folder / "report.json", meta, clips)
    report.timeline_png(folder / "timeline.png", curves, clips)
    print(f"[done] {sum(1 for c in clips if c.get('file'))} clips -> {folder}")


def main(argv=None):
    p = argparse.ArgumentParser("clipper", description="Gameplay highlight clipper")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("analyze"); a.add_argument("input"); _args(a); a.set_defaults(f=cmd_analyze)
    c = sub.add_parser("cut"); c.add_argument("input"); c.add_argument("--from-scores", required=True); _args(c); c.set_defaults(f=cmd_cut)
    r = sub.add_parser("run"); r.add_argument("target", metavar="URL_OR_FILE"); _args(r); r.set_defaults(f=cmd_run)
    args = p.parse_args(argv)
    try:
        args.f(args)
    except (RuntimeError, FileNotFoundError) as e:
        print(f"error: {e}", file=sys.stderr); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
