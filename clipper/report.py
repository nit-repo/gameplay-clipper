from __future__ import annotations
import json
from pathlib import Path
import numpy as np

BIN_S = 0.5


def write_scores(path, meta, curves, clips):
    d = {"meta": meta, "bin_seconds": BIN_S,
         "timeline": {k: np.round(np.asarray(v, float), 4).tolist() for k, v in curves.items()},
         "clips": clips}
    Path(path).write_text(json.dumps(d))


def write_report(path, meta, clips):
    Path(path).write_text(json.dumps({"meta": meta, "clips": clips}, indent=2))


def timeline_png(path, curves, clips) -> bool:
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return False
    t = np.arange(len(curves["score"])) * BIN_S / 60
    fig, ax = plt.subplots(3, 1, figsize=(14, 6), sharex=True)
    ax[0].plot(t, curves["score"], lw=.8); ax[0].set_ylabel("score")
    ax[1].plot(t, curves["video"], lw=.8, label="video"); ax[1].plot(t, curves["audio"], lw=.8, label="audio")
    ax[1].legend(loc="upper right"); ax[2].plot(t, curves["music_conf"], lw=.8, c="g"); ax[2].set_ylabel("music")
    for c in clips:
        for a in ax:
            a.axvspan(c["start"] / 60, c["end"] / 60, color="orange", alpha=.25)
    ax[2].set_xlabel("minutes")
    fig.tight_layout(); fig.savefig(path, dpi=90); plt.close(fig)
    return True
