# 360° Street View Tools

A small Python toolkit for preparing **Insta360 X3** (or any GPS-less 360° camera) footage for **Google Street View Studio**, using a **Strava GPX track** as the GPS source.

## The Problem

Insta360 X3 has no built-in GPS. When you export a video using Insta360 Studio, the file timestamp reflects the **export time**, not the **recording time**. Meanwhile, your Strava GPX track is anchored to real UTC. Street View Studio requires these to match — otherwise it rejects the video or can't place it on the map.

This toolkit bridges that gap.

---

## Tools

### `gpx_video_sync.py` — Single video sync
For processing one complete video at a time.

What it does:
1. Takes your local Kyiv recording time, converts to UTC automatically (DST-aware — no manual offset)
2. Reads video duration via ffprobe — no manual input needed
3. Trims the Strava GPX to exactly the video's time window, saves it alongside the video
4. Fixes internal MP4 box atoms (`creation_time`) via ffmpeg — no re-encoding, fast
5. Fixes EXIF timestamps via exiftool — all three date tags set to correct UTC

Result: a `.mp4` + `.gpx` pair ready to upload to Street View Studio.

---

### `video_trimmer.py` — Cut & sync in one step
For long rides where you want to split the footage, hide certain segments, or just keep file sizes manageable.

What it does:
1. You pick a video and GPX via file dialog
2. Enter the recording start time
3. Enter cut points in seconds: `30, 180, 181, 420`
4. Gets you separate clips with individual GPX files and correct timestamps:
```
ride_0с-30с.mp4   +   ride_0с-30с.gpx
ride_30с-3хв.mp4  +   ride_30с-3хв.gpx
ride_3хв-3хв01с.mp4  ← delete this one
ride_3хв01с-7хв.mp4  +   ride_3хв01с-7хв.gpx
...
```
Just delete the unwanted clips and upload the rest.

---

### `setup.py` — Dependency checker
Run once before first use. Checks Python packages and external tools, tells you exactly what's missing and where to get it.

---

### `camm_injector.py` — Embedded GPS track (experimental)
Injects a GPS track directly into the MP4 file using the **CAMM** format (Google's Camera Motion Metadata standard). Street View Studio can read it without a separate `.gpx` file.

> ⚠️ Currently experimental — Street View Studio didn't pick up the embedded track in testing. External `.gpx` works reliably, so CAMM is on hold for now.

---

## Workflow

**Short video, no cutting needed:**
```
python gpx_video_sync.py
```

**Long video, want to cut:**
```
python video_trimmer.py
```

Both tools use a file picker dialog — no need to type paths manually.

---

## Requirements

**Python packages** — installed automatically on first run:
```
gpxpy
pytz
```

**External tools** — install once and add to PATH:

| Tool | Download | Notes |
|------|----------|-------|
| exiftool | https://exiftool.org/ | Rename `exiftool(-k).exe` → `exiftool.exe`, put in `C:\Windows\` |
| ffmpeg + ffprobe | https://www.gyan.dev/ffmpeg/builds/ | Download `ffmpeg-release-essentials.zip`, put `bin\*.exe` in `C:\Windows\` |

Run `python setup.py` to verify everything is in place.

---

## Usage

### gpx_video_sync.py

Interactive mode — just run and answer prompts:
```
python gpx_video_sync.py
```

Or with arguments:
```
python gpx_video_sync.py --video ride.mp4 --gpx strava.gpx --start "2026-03-29 17:33:00"
```

| Flag | Description |
|------|-------------|
| `--video` | Path to `.mp4` video |
| `--gpx` | Path to Strava `.gpx` file |
| `--start` | Recording start in local Kyiv time (`YYYY-MM-DD HH:MM:SS`) |
| `--duration MM:SS` | Override duration (default: auto via ffprobe) |
| `--output-gpx` | Custom output path for trimmed GPX |
| `--no-fix-video` | Trim GPX only, skip timestamp fixing |
| `--verify-only` | Show current video timestamps without changes |

### video_trimmer.py

Interactive only — file dialogs for video and GPX, then:
```
python video_trimmer.py
```

---

## Street View Studio upload

After processing:
1. Upload the `.mp4` to Street View Studio
2. Click **⋮ → Upload GPX file** and select the matching `.gpx`
3. Studio will match GPS to video by timestamp

---

## Notes

- **Timezone:** Designed for `Europe/Kiev` with automatic summer/winter time detection. To adapt for another timezone, change the `KYIV_TZ` constant in both scripts.
- **No re-encoding:** ffmpeg uses `-c copy` for both trimming and remuxing — processing is fast (~15–30 seconds per 4 GB file for metadata fix; trimming speed depends on file size).
- **Cutting precision:** ffmpeg with `-c copy` cuts on keyframes, so segment boundaries may shift by up to ~1 second. For 360° cycling footage this is generally fine.
- **Minimum GPS points:** Street View Studio requires at least 10 GPS points per video. Very short clips (under ~10 seconds) may be rejected.
- **Tested with:** Insta360 X3, Strava GPX exports (1 point/second), Google Street View Studio, Windows 11.

---

## Camera & Platform

- **Camera:** Insta360 X3 (no GPS module)
- **GPS source:** Strava activity export (GPX)
- **Target:** Google Street View Studio
- **OS:** Windows (should work on Linux/macOS with minor path adjustments)
