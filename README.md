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
Options: `--out`, `--layout tv|blur|crop|smart` (default `tv`), `--ai-rank gemini|nvidia`, `--cookies-from-browser chrome`,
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

## Web frontend (Vercel) + your PC as the backend
`web/` is a static page deployed on Vercel; `server/app.py` runs on your PC and does all the work.
The browser talks straight to your PC through an HTTPS tunnel, so no video goes through Vercel.

1. PC: `pip install -e .[server]`, then
   `set CLIPPER_TOKEN=<long random string>` and `set CLIPPER_ALLOWED_ORIGIN=https://<your-app>.vercel.app`
   and `uvicorn server.app:app --port 8787`.
2. PC: expose it with a free Cloudflare quick tunnel: `cloudflared tunnel --url http://localhost:8787`
   (prints an `https://….trycloudflare.com` URL; it changes each run. Tailscale Funnel also works).
3. Deploy `web/` to Vercel (repo root has `vercel.json`). Open the site, paste the tunnel URL and token, Save.
4. Paste a YouTube URL and Start. Clips appear on the page and are also written to `web_out/` on the PC.

Security: the token is required for every call; the API accepts http(s) URLs only (never local paths) and serves
only mp4/json/png from its output folder. Run one job at a time. Anyone with the token can use your PC, so keep it secret.
The PC must be on and the tunnel running for the site to work.

### One-click start (Windows)
Copy `local.bat.example` to `local.bat`, fill in the token, then double-click `start.bat`: it opens the backend and the
tunnel. For a tunnel address that never changes, set `NGROK_DOMAIN` (free fixed domain at dashboard.ngrok.com) and
install ngrok. To start at login, press Win+R, run `shell:startup`, and put a shortcut to `start.bat` there.

### AI ranking from the web page
Put `GEMINI_API_KEY` in `local.bat` (free key: aistudio.google.com/apikey). The page reads `/api/config`, enables the AI option
only when a key exists on the PC, and defaults to Gemini. Only the top ~15 candidates are sent (4 small JPEG frames each).
Blend: final = 0.7 x (signal score / best signal score) + 0.3 x (AI score / 10). If Gemini is rate-limited the run still finishes.

### Web app (TheAIcut)
`web/` is a static, installable app (manifest + icons): dark neon theme, sidebar on PC and a bottom tab bar on phones.
Screens: New job (URL, hint chips, TV/AI/only-hints toggles, Run -> progress bar), Job (live stages, clip cards), Clips
(TV-framed grid, favourites, search, "..." menu, full-screen vertical player), Timeline (tap = hint, drag = range or skip
zone), History & settings. It only uses the existing API. Not wired to the PC yet: trim, background image and caption style (UI only), and delete (hides the clip in the app; the file
stays in your clips folder). Favourites and hidden clips are stored in the browser.

Captions on the wall can be turned off per job: the New job "Captions" toggle (or `--no-caption` on the CLI); the Off choice in Caption style makes that the default in the app. The caption text is the AI note, so it only appears when the AI ranker ran.

### Hints
Hints are in video seconds. A time hint (`9:00 label`) or range (`9:00-9:40 label`) is always cut, even if the action score is low; the label becomes the
caption and file name when the AI gave none. A skip zone (`skip 0:00-5:00`) is never cut and its seconds can't win a peak. "Only hints" cuts just the hints (it
needs at least one). Hinted clips always count first toward `--top`; the rest of the slots are filled by score. On the CLI: `--hints-file hints.json`, `--only-hints`.
"Only skips" ignores time/range hints and runs the normal search everywhere except your skip zones (needs at least one). It can't be combined with "Only hints".
Skipped seconds never reach the AI: the frame sampler refuses any time inside a skip zone (`--only-skips` on the CLI).

### 1080p clips
The scoring copy is 720p. Clips are rendered from a 1080p source, fetched like this (each step only if the one before failed, and every file is checked with ffprobe):
1. before scoring, the tool asks YouTube which resolutions are offered (`[fetch] YouTube offers up to 1080p`);
2. a 1080p download of just that clip's section;
3. the whole 1080p video, downloaded once and reused by every clip (only after a section failed; later clips skip sections);
4. the whole video again with other player clients (`player_clients`, default tv, web_safari, mweb).
If nothing reaches 1080p the clip falls back to the 720p copy, with a warning in the log and `"fallback": true` in the report. Each clip records its `source_height`
and the app shows a 1080p / 720p badge on it. **Require 1080p** (toggle, `--require-1080p`, or `require_1080p = true`) skips such a clip instead and stops the
job early if YouTube doesn't offer 1080p at all. A 720p clip has an **Upgrade to 1080p** menu item that re-cuts just that clip in strict mode. Also helps:
`py -m pip install -U yt-dlp`, a JavaScript runtime (`winget install DenoLand.Deno`), and `full_download = true` to always fetch the whole video.
Fresh stream VODs often only have 720p until YouTube finishes processing the HD version.
