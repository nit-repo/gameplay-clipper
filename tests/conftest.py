import subprocess, wave
import numpy as np
import pytest

SR = 22050
# 0-25 calm | 25-45 ACTION | 45-65 loud song + static video | 65-90 calm
DUR = 90


def make_video(path, tmp):
    rng = np.random.default_rng(0)
    fps, w, h = 10, 320, 180
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
           "-i", "-", "-i", str(tmp / "a.wav"), "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac",
           "-shortest", str(path)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    base = np.tile(np.linspace(60, 140, w, dtype=np.uint8), (h, 1))
    for i in range(DUR * fps):
        t = i / fps
        f = np.stack([base] * 3, -1).copy()
        if 25 <= t < 45:                         # fast motion + flashes + random cuts
            f = np.roll(f, int(i * 37) % w, axis=1)
            f[rng.integers(0, h - 40):, rng.integers(0, w - 60):][:40, :60] = rng.integers(0, 255, 3)
            if i % 7 == 0:
                f[:] = 255
        p.stdin.write(f.tobytes())
    p.stdin.close(); p.wait()


def make_audio(path):
    rng = np.random.default_rng(1)
    t = np.arange(DUR * SR) / SR
    song = 0.15 * (np.sin(2 * np.pi * 220 * t) + 0.5 * np.sin(2 * np.pi * 330 * t) + 0.3 * np.sin(2 * np.pi * 440 * t))
    song *= 1 + 0.2 * (np.sin(2 * np.pi * 2 * t) > 0)               # steady 120 bpm pulse
    song[45 * SR:65 * SR] *= 3                                      # loud cutscene song
    y = song.copy()
    for s in np.arange(25, 45, 0.7):                                # noise bursts (gunfire)
        i = int(s * SR); n = int(0.08 * SR)
        y[i:i + n] += rng.normal(0, 0.6, n) * np.hanning(n)
    y = np.clip(y, -1, 1)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(SR)
        f.writeframes((y * 32767).astype(np.int16).tobytes())


@pytest.fixture(scope="session")
def synth(tmp_path_factory):
    d = tmp_path_factory.mktemp("synth")
    make_audio(d / "a.wav")
    make_video(d / "synth.mp4", d)
    return str(d / "synth.mp4")
