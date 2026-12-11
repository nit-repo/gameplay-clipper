# Gameplay Highlight Clipper

Free, local, OpusClip-style tool: finds the heavy action moments in raw gameplay recordings (no face cam)
and cuts them into vertical 1080x1920 clips. Original game audio (radio songs included) is kept as recorded.
Analysis runs on CPU at 320 px / 5 fps; the GPU is only used for NVENC encoding. No API key needed.

## Install (Windows, GTX 1050)
1. Install Python 3.10+ (tick "Add to PATH").
2. Install the FFmpeg **full** build from gyan.dev and add its `bin` folder to PATH.
3. Confirm NVENC: `ffmpeg -encoders | findstr nvenc` (if missing/failing, update NVIDIA drivers; the tool falls back to libx264 automatically).
4. `pip install -e .[plot,ai]` in this folder. Keep yt-dlp fresh: `pip install -U yt-dlp`.
5. `copy clipper.toml.example clipper.toml` and set `output_dir`.

## Synced folder -> phone
Install Google Drive for desktop or Dropbox, point `output_dir` at a folder inside it (e.g. `G:\My Drive\Clips`),
run once and check the clips show up in the phone app. Each run gets `<date>_<title>/` with
`01_score87_<description>.mp4`, `report.json` and `timeline.png`. Clips are copied under a hidden temp name and
renamed when complete, so half-written files are never synced. The tool never reads that folder back: delete freely.

## Usage
```
clipper run "https://youtube.com/watch?v=..." --top 8       # one-hour stream, unattended
clipper run recording.mkv --top 5 --min 15 --max 45 --layout blur
clipper analyze INPUT.mp4                                    # INPUT.scores.json + timeline PNG
clipper cut INPUT.mp4 --from-scores INPUT.scores.json
```
Options: `--out`, `--layout blur|crop|smart`, `--ai-rank gemini|nvidia`, `--cookies-from-browser chrome`,
`--chunk-minutes 10`, `--weights video=0.6,audio=0.4`, `--cpu-encode`.
Long videos are processed in 10-minute chunks (30 s overlap) cached in `work/<id>/`; re-running the same command resumes.
YouTube input: a 720p copy is downloaded for scoring; only each chosen clip's 1080p section is fetched
(full 1080p download as fallback).

## How it detects action
Video (music-proof): motion (frame diff + Farneback flow), camera shake, scene cuts, flash/brightness spikes.
Audio (music-aware): loudness relative to a rolling 10 s median, spectral flux x flatness (noisy transients),
HPSS percussive onsets with on-beat onsets down-weighted, and a music-confidence score that lowers the audio
weight while a song plays. Score = 0.6 video + 0.4 audio (scaled by music confidence), smoothed 2.5 s, gated by
motion so loud static cutscenes can't win. Peaks use 20 s non-max suppression; windows start ~3 s before the ramp,
end when the score stays under 40% of peak for 2 s, and snap to calm/quiet/cut moments.
Note: audio is re-encoded to AAC (192k) only because the 0.3 s fades require it; it is not replaced or mixed.

## Optional AI ranking
Only the top ~15 candidates are sent (3-4 JPEG frames of 512 px each). Set `GEMINI_API_KEY` (free key from
Google AI Studio; free-tier prompts may be used by Google) or `NVIDIA_API_KEY` (build.nvidia.com). Model names are in
`clipper.toml`. Final = 0.7 x signal + 0.3 x AI. API errors/429s never stop the run.

## Tips
Record game audio only (no mic) at constant frame rate. Use `--cookies-from-browser` only for your own private
videos. Tune `weights`, `min_gap` and the motion gate in `scoring.py` against real footage; damage-tint detection is
not implemented yet (HUD unknown).

## Copyright
GTA's radio uses licensed commercial songs. Clips that keep them may be muted, claimed or blocked on YouTube, TikTok
and Instagram. Check Rockstar's current video policy too.

## Tests
`pytest` (synthetic video/audio; no network). The YouTube fetch and real-footage checks are manual.
