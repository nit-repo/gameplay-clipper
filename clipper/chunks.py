"""Chunked feature extraction with on-disk cache and resume."""
from __future__ import annotations
import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np
from . import probe, video_feats, audio_feats

BIN_S = 0.5
ALL_KEYS = video_feats.VIDEO_KEYS + audio_feats.AUDIO_KEYS


def video_id(path: str, explicit: str | None = None) -> str:
    if explicit:
        return explicit
    st = os.stat(path)
    return hashlib.sha1(f"{os.path.abspath(path)}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:12]


def _fit(a, n):
    a = np.asarray(a, np.float32)[:n]
    if len(a) == 0:
        return np.zeros(n, np.float32)
    return np.pad(a, (0, n - len(a)), mode="edge")


def compute(path, work_dir="work", chunk_seconds=600.0, overlap=30.0, vid=None, progress=print):
    """Return (features dict of arrays on 0.5 s bins, info). Resumes from cached chunks."""
    info = probe.probe(path)
    dur = info["duration"]
    nb = int(np.ceil(dur / BIN_S))
    L = max(BIN_S, round(chunk_seconds / BIN_S) * BIN_S)
    ov = round(overlap / BIN_S) * BIN_S
    n_chunks = max(1, int(np.ceil(dur / L)))
    cdir = Path(work_dir) / video_id(path, vid) / f"c{int(L)}"
    cdir.mkdir(parents=True, exist_ok=True)
    feats = {k: np.zeros(nb, np.float32) for k in ALL_KEYS}
    for i in range(n_chunks):
        core0, core1 = int(round(i * L / BIN_S)), min(nb, int(round((i + 1) * L / BIN_S)))
        f = cdir / f"chunk_{i:03d}.npz"
        data = None
        if f.exists():
            try:
                with np.load(f) as z:
                    data = {k: z[k] for k in ALL_KEYS}
                    if len(data[ALL_KEYS[0]]) != core1 - core0:
                        data = None
            except Exception:
                data = None
        if data is None:
            progress(f"chunk {i + 1}/{n_chunks}")
            ps = max(0.0, i * L - ov / 2)
            pe = min(dur, (i + 1) * L + ov / 2)
            pn = int(np.ceil((pe - ps) / BIN_S))
            with ThreadPoolExecutor(2) as ex:
                fa = ex.submit(audio_feats.extract, path, ps, pe - ps, pn, info["has_audio"])
                fv = video_feats.extract(path, ps, pe - ps, pn)
                fa = fa.result()
            off = core0 - int(round(ps / BIN_S))
            data = {k: _fit(np.asarray({**fv, **fa}[k])[off:off + (core1 - core0)], core1 - core0)
                    for k in ALL_KEYS}
            tmp = f.with_suffix(".tmp.npz")
            np.savez(tmp, **data)
            os.replace(tmp, f)
        else:
            progress(f"chunk {i + 1}/{n_chunks} (cached)")
        for k in ALL_KEYS:
            feats[k][core0:core1] = data[k]
    return feats, info
