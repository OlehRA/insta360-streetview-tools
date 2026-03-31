"""
video_trimmer.py
================
Нарізка 360° відео (Insta360 X3) на кілька шматків з автоматичним
формуванням GPX-треку і виправленням метаданих для кожного шматка.

Workflow:
  1. Вибираєш відео (.mp4) через діалог
  2. Вибираєш GPX-трек (.gpx) через діалог
  3. Вводиш локальний київський час початку відео
  4. Вводиш точки розрізів у секундах: 5, 50, 51, 120
     отримуєш шматки: 0-5, 5-50, 50-51, 51-кінець
  5. Кожен шматок отримує свій .gpx і правильний час у метаданих

Використання:
  python video_trimmer.py

Залежності: ті самі що в gpx_video_sync.py
"""

import subprocess
import sys
import os
import shutil
from datetime import datetime, timedelta


def _ensure_pip(package, import_name=None):
    name = import_name or package
    try:
        __import__(name)
    except ImportError:
        print(f"Installing {package}...")
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", package],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )

_ensure_pip("gpxpy")
_ensure_pip("pytz")

import gpxpy
import gpxpy.gpx
from pytz import timezone
import pytz

try:
    import tkinter as tk
    from tkinter import filedialog
    TK_AVAILABLE = True
except ImportError:
    TK_AVAILABLE = False

KYIV_TZ = timezone("Europe/Kiev")


def check_tool(name):
    if shutil.which(name) is None:
        print(f"ERROR: '{name}' not found in PATH.")
        if name == "exiftool":
            print("  Download from https://exiftool.org/")
        elif name in ("ffprobe", "ffmpeg"):
            print("  Download from https://www.gyan.dev/ffmpeg/builds/")
        return False
    return True


def _pick_file(title, filetypes):
    if TK_AVAILABLE:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askopenfilename(title=title, filetypes=filetypes)
        root.destroy()
        if path:
            print(f"{title}:\n  {path}")
            return path
        print("No file selected, enter path manually:")
    return input(f"{title}: ").strip().strip('"')


def local_to_utc(local_dt_str):
    local_dt = datetime.strptime(local_dt_str, "%Y-%m-%d %H:%M:%S")
    kyiv_dt = KYIV_TZ.localize(local_dt, is_dst=None)
    utc_dt = kyiv_dt.astimezone(pytz.utc)
    hours = int(kyiv_dt.utcoffset().total_seconds() // 3600)
    print(f"Local time: {local_dt_str} (Kyiv, UTC+{hours})")
    print(f"UTC:         {utc_dt.strftime('%Y-%m-%d %H:%M:%S')}")
    return utc_dt.replace(tzinfo=None)


def get_video_duration(video_path):
    if not check_tool("ffprobe"):
        return None
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        video_path
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        duration = float(result.stdout.strip())
        m, s = divmod(int(duration), 60)
        print(f"Video duration: {m}min {s:02d}sec ({duration:.1f}s)")
        return duration
    except (subprocess.CalledProcessError, ValueError) as e:
        print(f"Could not determine duration: {e}")
        return None


def parse_cut_points(raw, total_duration):
    if not raw.strip():
        return [0.0, total_duration]
    points = []
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            val = float(part)
            if 0 < val < total_duration:
                points.append(val)
            else:
                print(f"  Skipping {val} (out of range 0–{total_duration:.1f}s)")
        except ValueError:
            print(f"  Skipping '{part}' (not a number)")
    return [0.0] + sorted(set(points)) + [total_duration]


def trim_gpx_segment(gpx_path, utc_start, offset_start, offset_end):
    seg_utc_start = utc_start + timedelta(seconds=offset_start)
    seg_utc_end   = utc_start + timedelta(seconds=offset_end)
    with open(gpx_path, "r", encoding="utf-8") as f:
        gpx = gpxpy.parse(f)
    points = []
    for track in gpx.tracks:
        for segment in track.segments:
            for point in segment.points:
                if point.time is None:
                    continue
                pt = point.time.replace(tzinfo=None)
                if seg_utc_start <= pt <= seg_utc_end:
                    points.append(point)
    track_name = gpx.tracks[0].name if gpx.tracks else "Trimmed track"
    track_type = gpx.tracks[0].type if gpx.tracks else "cycling"
    return points, track_name, track_type


def _esc(s):
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def write_gpx(points, track_name, track_type, output_path):
    out = []
    out.append('<?xml version="1.0" encoding="UTF-8"?>')
    out.append('<gpx version="1.1" creator="video_trimmer"')
    out.append('  xmlns="http://www.topografix.com/GPX/1/1"')
    out.append('  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"')
    out.append('  xsi:schemaLocation="http://www.topografix.com/GPX/1/1 http://www.topografix.com/GPX/1/1/gpx.xsd">')
    out.append("  <trk>")
    out.append("    <n>" + _esc(track_name) + "</n>")
    out.append("    <type>" + _esc(track_type) + "</type>")
    out.append("    <trkseg>")
    for p in points:
        t = p.time.strftime("%Y-%m-%dT%H:%M:%SZ")
        out.append(f'      <trkpt lat="{p.latitude:.7f}" lon="{p.longitude:.7f}">')
        if p.elevation is not None:
            out.append(f"        <ele>{p.elevation:.1f}</ele>")
        out.append(f"        <time>{t}</time>")
        out.append("      </trkpt>")
    out.append("    </trkseg>")
    out.append("  </trk>")
    out.append("</gpx>")
    with open(output_path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def cut_video_segment(video_path, out_path, start_sec, duration_sec):
    cmd = [
        "ffmpeg", "-y",
        "-ss", str(start_sec),
        "-i", video_path,
        "-t", str(duration_sec),
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        out_path
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"  ffmpeg error:\n{result.stderr[-400:]}")
    return result.returncode == 0


def fix_video_metadata(video_path, utc_start):
    if not check_tool("ffmpeg") or not check_tool("exiftool"):
        return False
    time_iso  = utc_start.strftime("%Y-%m-%dT%H:%M:%SZ")
    time_exif = utc_start.strftime("%Y:%m:%d %H:%M:%S")
    base, ext = os.path.splitext(video_path)
    tmp_path  = base + "_tmp" + ext

    cmd_ff = [
        "ffmpeg", "-y", "-i", video_path,
        "-c", "copy", "-map_metadata", "0",
        "-metadata", f"creation_time={time_iso}",
        "-movflags", "use_metadata_tags+faststart",
        tmp_path
    ]
    r = subprocess.run(cmd_ff, capture_output=True, text=True)
    if r.returncode != 0:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        return False
    os.replace(tmp_path, video_path)

    cmd_ex = [
        "exiftool", "-charset", "filename=UTF8",
        f"-CreateDate={time_exif}", f"-ModifyDate={time_exif}",
        f"-TrackCreateDate={time_exif}", f"-TrackModifyDate={time_exif}",
        f"-MediaCreateDate={time_exif}", f"-MediaModifyDate={time_exif}",
        "-overwrite_original", video_path
    ]
    subprocess.run(cmd_ex, capture_output=True, text=True)
    return True


def format_time(sec):
    sec = int(sec)
    m, s = divmod(sec, 60)
    if m > 0:
        return f"{m}хв{s:02d}с" if s > 0 else f"{m}хв"
    return f"{s}с"


def main():
    print("=" * 57)
    print("  Video Trimmer for Street View Studio")
    print("  Insta360 X3 / Strava GPX / Windows")
    print("=" * 57)

    if not check_tool("ffmpeg") or not check_tool("ffprobe"):
        sys.exit(1)

    print()
    video_path = _pick_file("Select video file (.mp4)",
                            [("MP4 відео", "*.mp4"), ("Всі файли", "*.*")])
    if not video_path or not os.path.exists(video_path):
        print("ERROR: video not selected"); sys.exit(1)

    print()
    gpx_path = _pick_file("Select GPX track (Strava)",
                          [("GPX трек", "*.gpx"), ("Всі файли", "*.*")])
    if not gpx_path or not os.path.exists(gpx_path):
        print("ERROR: GPX not selected"); sys.exit(1)

    print()
    start_str = input('Recording start (Kyiv local time, "YYYY-MM-DD HH:MM:SS"): ').strip()
    try:
        utc_start = local_to_utc(start_str)
    except ValueError as e:
        print(f"ERROR: {e}"); sys.exit(1)

    total_duration = get_video_duration(video_path)
    if total_duration is None:
        sys.exit(1)

    print()
    m, s = divmod(int(total_duration), 60)
    print(f"Duration: {m}min {s:02d}s ({total_duration:.1f}s)")
    print("Enter cut points in seconds, comma-separated.")
    print('Example: 5, 50, 51, 120, 300')
    print("(press Enter to skip cutting — one full segment)")
    raw = input("Cut points: ").strip()

    cut_points = parse_cut_points(raw, total_duration)
    segments = list(zip(cut_points[:-1], cut_points[1:]))

    print(f"\nWill create {len(segments)} segment(s):")
    for i, (t0, t1) in enumerate(segments, 1):
        print(f"  {i}. {format_time(t0)} → {format_time(t1)}  ({t1-t0:.1f}s)")

    print()
    confirm = input("Continue? (Enter = yes, n = no): ").strip().lower()
    if confirm == "n":
        print("Cancelled."); sys.exit(0)

    video_dir  = os.path.dirname(os.path.abspath(video_path))
    video_name = os.path.splitext(os.path.basename(video_path))[0]

    print()
    results = []
    for i, (t0, t1) in enumerate(segments, 1):
        duration = t1 - t0
        label     = f"{format_time(t0)}-{format_time(t1)}"
        out_video = os.path.join(video_dir, f"{video_name}_{label}.mp4")
        out_gpx   = os.path.join(video_dir, f"{video_name}_{label}.gpx")

        print(f"[{i}/{len(segments)}] {label}  ({duration:.1f}s)")

        print("  Cutting video...", end=" ", flush=True)
        if not cut_video_segment(video_path, out_video, t0, duration):
            results.append((label, False)); continue
        print("OK")

        seg_utc = utc_start + timedelta(seconds=t0)
        gpx_points, track_name, track_type = trim_gpx_segment(
            gpx_path, utc_start, t0, t1
        )
        write_gpx(gpx_points, track_name, track_type, out_gpx)
        print(f"  GPX: {len(gpx_points)} points → {os.path.basename(out_gpx)}")

        print("  Metadata...", end=" ", flush=True)
        fix_video_metadata(out_video, seg_utc)
        print(f"OK  ({seg_utc.strftime('%H:%M:%S')} UTC)")

        results.append((label, True, out_video, out_gpx, len(gpx_points)))
        print()

    print("=" * 57)
    print("Done! Results:")
    print()
    ok_count = 0
    for r in results:
        if r[1]:
            label, _, vid, gpx, pts = r
            status = "⚠️  few points" if pts < 10 else ""
            print(f"  {label}")
            print(f"    {os.path.basename(vid)}")
            print(f"    {os.path.basename(gpx)}  ({pts} points) {status}")
            ok_count += 1
        else:
            print(f"  {r[0]}  ← CUT ERROR")
    print()
    print(f"Completed: {ok_count}/{len(results)}")
    print()
    print("In Street View Studio for each video:")
    print("  upload .mp4, then '⋮' → 'Upload GPX file'")
    print("=" * 57)


if __name__ == "__main__":
    main()
