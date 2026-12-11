"""Music-aware audio signals on a 0.5 s timeline."""
from __future__ import annotations
import subprocess
import numpy as np
from scipy.ndimage import median_filter, uniform_filter1d

BIN_S = 0.5
SR = 22050
HOP = 512
AUDIO_KEYS = ("rel_loud", "transient", "perc_offbeat", "music_conf")


def _decode(path, start, dur):
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start}", "-t", f"{dur}", "-i", str(path), "-vn",
           "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    r = subprocess.run(cmd, capture_output=True)
    return np.frombuffer(r.stdout, np.float32)


def _to_bins(x, nbins, agg="max"):
    idx = np.minimum((np.arange(len(x)) * HOP / SR / BIN_S).astype(int), nbins - 1)
    out = np.zeros(nbins, np.float32)
    if agg == "max":
        np.maximum.at(out, idx, x)
    else:
        np.add.at(out, idx, x)
        out /= np.maximum(np.bincount(idx, minlength=nbins), 1)
    return out


def _periodicity(env, nbins):
    """Autocorrelation peak strength of onset envelope (steady tempo => high)."""
    fps = SR / HOP
    win, step = int(8 * fps), int(2 * fps)
    lo, hi = int(0.3 * fps), int(1.0 * fps)
    pts, vals = [], []
    for s in range(0, max(len(env) - win, 0) + 1, step):
        e = env[s:s + win] - env[s:s + win].mean()
        if len(e) < hi + 2 or e.std() < 1e-6:
            v = 0.0
        else:
            ac = np.correlate(e, e, "full")[len(e) - 1:]
            v = float(np.clip(ac[lo:hi].max() / (ac[0] + 1e-9), 0, 1))
        pts.append((s + win / 2) / fps / BIN_S); vals.append(v)
    if not pts:
        return np.zeros(nbins, np.float32)
    return np.interp(np.arange(nbins), pts, vals).astype(np.float32)


def extract(path, start, dur, nbins=None, has_audio=True) -> dict:
    import librosa
    nbins = nbins or int(np.ceil(dur / BIN_S))
    z = {k: np.zeros(nbins, np.float32) for k in AUDIO_KEYS}
    y = _decode(path, start, dur) if has_audio else np.zeros(0, np.float32)
    if len(y) < 4096:
        return z
    S = np.abs(librosa.stft(y, n_fft=1024, hop_length=HOP))
    rms = librosa.feature.rms(S=S, frame_length=1024)[0]
    flat = librosa.feature.spectral_flatness(S=S)[0]
    db = librosa.power_to_db(S ** 2)
    flux = librosa.onset.onset_strength(S=db, sr=SR, hop_length=HOP)
    _, P = librosa.decompose.hpss(S)
    perc = librosa.onset.onset_strength(S=librosa.power_to_db(P ** 2), sr=SR, hop_length=HOP)
    # beat grid: onsets on the grid are downweighted (music drums repeat; gunfire does not)
    try:
        _, beats = librosa.beat.beat_track(onset_envelope=perc, sr=SR, hop_length=HOP)
    except Exception:
        beats = np.array([], int)
    if len(beats) >= 4:
        dist = np.abs(np.arange(len(perc))[:, None] - beats[None, :]).min(1)
        off = np.clip(dist / 4.0, 0, 1)            # within ~90 ms of a beat => on-grid
        perc_off = perc * (0.25 + 0.75 * off)
    else:
        perc_off = perc
    n = min(len(rms), len(flat), len(flux), len(perc_off))
    # relative loudness: dB RMS minus rolling 10 s median
    loud = _to_bins(librosa.amplitude_to_db(rms[:n] + 1e-6), nbins, "mean")
    base = median_filter(loud, size=21, mode="nearest")
    z["rel_loud"] = np.clip(loud - base, 0, None)
    z["transient"] = _to_bins(flux[:n] * flat[:n], nbins, "max")
    z["perc_offbeat"] = _to_bins(perc_off[:n], nbins, "max")
    # music confidence: tonal + steady loudness + steady tempo
    fl = _to_bins(flat[:n], nbins, "mean")
    tonal = np.clip(1 - fl / 0.3, 0, 1)
    sd = np.sqrt(np.maximum(uniform_filter1d(loud ** 2, 20) - uniform_filter1d(loud, 20) ** 2, 0))
    steady = np.clip(1 - sd / 6, 0, 1)
    mc = 0.4 * tonal + 0.3 * steady + 0.3 * _periodicity(perc[:n], nbins)
    z["music_conf"] = uniform_filter1d(mc, 6).astype(np.float32)
    return z
