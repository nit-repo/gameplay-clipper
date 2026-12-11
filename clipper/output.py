"""Delivery into the synced folder: per-run subfolder, sortable names, no half-written files."""
from __future__ import annotations
import datetime as dt
import os
import re
import shutil
from pathlib import Path


def slug(s: str, n=40) -> str:
    s = re.sub(r"[^\w\- ]+", "", s or "", flags=re.U).strip().replace(" ", "_")
    return s[:n] or "clip"


def run_folder(base, title, today=None) -> Path:
    d = Path(base) / f"{today or dt.date.today().isoformat()}_{slug(title, 60)}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def clip_name(rank, score, desc="") -> str:
    return f"{rank:02d}_score{int(round(score * 100)):02d}" + (f"_{slug(desc, 40)}" if desc else "") + ".mp4"


def deliver(local_file, dest_dir, name) -> Path:
    """Copy under a hidden temp name (sync apps skip it), then atomically rename into place."""
    dest = Path(dest_dir) / name
    tmp = Path(dest_dir) / f".~{name}.part"
    shutil.copyfile(local_file, tmp)
    os.replace(tmp, dest)
    os.remove(local_file)
    return dest
