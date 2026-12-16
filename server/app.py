"""PC-side backend: runs clipper jobs and serves the resulting clips to the Vercel frontend.

Run:  CLIPPER_TOKEN=secret CLIPPER_ALLOWED_ORIGIN=https://your-app.vercel.app uvicorn server.app:app --port 8787
Expose over HTTPS with a tunnel (see README) - never port-forward it raw.
"""
from __future__ import annotations
import hmac
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from clipper.scoring import normalize_hints

OUT = Path(os.environ.get("CLIPPER_OUT", "web_out")).resolve()
TOKEN = os.environ.get("CLIPPER_TOKEN", "")
ORIGIN = os.environ.get("CLIPPER_ALLOWED_ORIGIN", "http://localhost:3000")
OUT.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="clipper backend")
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in ORIGIN.split(",")],
                   allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type", "ngrok-skip-browser-warning"])

JOBS: dict[str, dict] = {}
LOCK = threading.Lock()
RUN_SLOT = threading.Semaphore(1)       # one GPU/CPU-heavy job at a time on the PC


def auth(request: Request, token: str = Query("")):
    """Bearer header for API calls; ?token= for <video src> which can't set headers."""
    if not TOKEN:
        raise HTTPException(503, "CLIPPER_TOKEN is not set on the server")
    got = request.headers.get("authorization", "").removeprefix("Bearer ").strip() or token
    if not hmac.compare_digest(got, TOKEN):
        raise HTTPException(401, "bad token")


class JobIn(BaseModel):
    url: str = Field(pattern=r"^https?://")          # URLs only: the web must never name local paths
    top: int = Field(5, ge=1, le=20)
    min_len: float = Field(15, ge=5, le=60)
    max_len: float = Field(45, ge=10, le=90)
    layout: str = Field("tv", pattern="^(tv|blur|crop|smart)$")
    ai_rank: str = Field("", pattern="^(|gemini|nvidia)$")
    hints: list[dict] = Field(default_factory=list, max_length=100)   # [{type, at|from+to, label}] in video seconds
    only_hints: bool = False
    require_1080p: bool = False                      # skip a clip rather than use the 720p copy
    only_skips: bool = False                          # ignore hints; auto-find everywhere except the skip zones
    captions: bool = True                            # caption on the wall above the TV (TV layout + AI note only)


def _run(job_id: str, j: JobIn):
    cmd = [sys.executable, "-u", "-m", "clipper.cli", "run", j.url, "--top", str(j.top), "--min", str(j.min_len),
           "--max", str(j.max_len), "--layout", j.layout, "--out", str(OUT)]
    if j.ai_rank:
        cmd += ["--ai-rank", j.ai_rank]
    if not j.captions:
        cmd += ["--no-caption"]
    hints = normalize_hints(j.hints)
    if hints:
        hf = Path(os.environ.get("CLIPPER_WORK", "work")) / "hints" / f"{job_id}.json"
        hf.parent.mkdir(parents=True, exist_ok=True)
        hf.write_text(json.dumps(hints))
        cmd += ["--hints-file", str(hf)]
    if j.only_hints:
        cmd += ["--only-hints"]
    if j.only_skips:
        cmd += ["--only-skips"]
    if j.require_1080p:
        cmd += ["--require-1080p"]
    job = JOBS[job_id]
    with RUN_SLOT:
        job.update(status="running", stage="starting")
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in p.stdout:
            line = line.strip()
            job["log"] = (job["log"] + [line])[-30:]
            job["stage"] = line
            m = re.match(r"\[done\].* -> (.+)$", line)
            if m:
                job["run"] = Path(m.group(1)).name
        code = p.wait()
    job["status"] = "done" if code == 0 and job.get("run") else "failed"
    job["finished"] = time.time()


def ai_available() -> dict:
    return {"gemini": bool(os.environ.get("GEMINI_API_KEY")), "nvidia": bool(os.environ.get("NVIDIA_API_KEY"))}


@app.get("/api/config", dependencies=[Depends(auth)])
def config():
    """Which AI rankers have a key on this PC (never the key itself)."""
    from clipper import config as cc
    from clipper.rankers import DailyBudget
    cfg = cc.load()
    left = DailyBudget(Path(cfg["work_dir"]) / "gemini_usage.json", cfg["ranker"]["daily_limit"]).left()
    return {"ai": ai_available(), "gemini_left_today": left, "gemini_candidates": cfg["ranker"]["candidates"]}


@app.get("/api/health")
def health():
    return {"ok": True}


@app.post("/api/jobs", dependencies=[Depends(auth)])
def create_job(j: JobIn):
    if j.only_hints and not any(h["type"] == "hint" for h in normalize_hints(j.hints)):
        raise HTTPException(400, "Only hints needs at least one hint (a time or a range)")
    if j.only_hints and j.only_skips:
        raise HTTPException(400, "Choose either Only hints or Only skips, not both")
    if j.only_skips and not any(h["type"] == "skip" for h in normalize_hints(j.hints)):
        raise HTTPException(400, "Only skips needs at least one skip zone")
    if j.ai_rank and not ai_available().get(j.ai_rank):
        raise HTTPException(400, f"{j.ai_rank.upper()}_API_KEY is not set on the server PC")
    jid = uuid.uuid4().hex[:10]
    with LOCK:
        JOBS[jid] = {"id": jid, "url": j.url, "status": "queued", "stage": "queued", "log": [],
                     "run": None, "created": time.time()}
    threading.Thread(target=_run, args=(jid, j), daemon=True).start()
    return JOBS[jid]


@app.get("/api/jobs", dependencies=[Depends(auth)])
def list_jobs():
    return sorted(JOBS.values(), key=lambda x: -x["created"])


@app.get("/api/jobs/{jid}", dependencies=[Depends(auth)])
def get_job(jid: str):
    if jid not in JOBS:
        raise HTTPException(404)
    return JOBS[jid]


def _safe(*parts: str) -> Path:
    p = OUT.joinpath(*parts).resolve()
    if OUT not in p.parents:
        raise HTTPException(400, "bad path")
    return p


@app.get("/api/runs", dependencies=[Depends(auth)])
def runs():
    out = []
    for d in sorted((x for x in OUT.iterdir() if x.is_dir()), reverse=True):
        r = d / "report.json"
        if r.exists():
            rep = json.loads(r.read_text())
            out.append({"run": d.name, "title": rep["meta"].get("title", d.name), "clips": [
                {"file": c.get("file"), "start": c["start"], "end": c["end"],
                 "score": c.get("final_score", c["signal_score"]),
                 "description": (c.get("ai") or {}).get("description", ""),
                 "ai_score": (c.get("ai") or {}).get("score"),
                 "source_height": c.get("source_height"), "fallback": bool(c.get("fallback"))} for c in rep["clips"] if c.get("file")]})
    return out


@app.get("/files/{run}/{name}", dependencies=[Depends(auth)])
def files(run: str, name: str):
    p = _safe(run, name)
    if not p.is_file() or p.suffix not in (".mp4", ".json", ".png"):
        raise HTTPException(404)
    return FileResponse(p)          # Starlette FileResponse supports Range requests (video seeking)
