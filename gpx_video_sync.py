"""
gpx_video_sync.py
=================
Синхронізація відео Insta360 X3 з GPX-треком Strava для Street View Studio.

Що робить:
  1. Конвертує локальний київський час → UTC (автоматично літній/зимовий)
  2. Визначає тривалість відео через ffprobe (або вручну)
  3. Вирізає відповідний відрізок GPX → зберігає поруч із відео (.gpx)
  4. Виправляє внутрішні MP4 box-атоми (creation_time) через ffmpeg -c copy
  5. Виправляє EXIF метадані часу у .mp4 через exiftool (UTC, без зсуву)

Перший запуск: python setup.py   (встановить всі залежності)

External tools:
  - exiftool:    https://exiftool.org/
  - ffmpeg:      https://www.gyan.dev/ffmpeg/builds/

Використання:
  python gpx_video_sync.py
  python gpx_video_sync.py --video відео.mp4 --gpx трек.gpx --start "2026-03-29 13:49:53"
"""

import argparse
import subprocess
import sys
import os
import shutil
from datetime import datetime, timedelta
try:
    import tkinter as tk
    from tkinter import filedialog
    TK_AVAILABLE = True
except ImportError:
    TK_AVAILABLE = False


# ── Автоматична установка pip-пакетів ────────────────────────────────────────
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
        print(f"OK: {package} installed")

_ensure_pip("gpxpy")
_ensure_pip("pytz")

import gpxpy
import gpxpy.gpx
from pytz import timezone
import pytz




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


def local_to_utc(local_dt_str):
    local_dt = datetime.strptime(local_dt_str, "%Y-%m-%d %H:%M:%S")
    kyiv_dt = KYIV_TZ.localize(local_dt, is_dst=None)
    utc_dt = kyiv_dt.astimezone(pytz.utc)
    offset = kyiv_dt.utcoffset()
    hours = int(offset.total_seconds() // 3600)
    print(f"Local time:  {local_dt_str} (Kyiv, UTC+{hours})")
    print(f"UTC:          {utc_dt.strftime('%Y-%m-%d %H:%M:%S')}")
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


def parse_duration(duration_str):
    duration_str = duration_str.strip()
    if ":" in duration_str:
        parts = duration_str.split(":")
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        elif len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    return float(duration_str)


def trim_gpx(gpx_path, utc_start, duration_sec, output_path):
    """
    Вирізає відрізок GPX і зберігає чистий XML без gpxpy-артефактів.
    Namespace-и беруться з оригінального файлу — Street View Studio
    читає їх без проблем.
    """
    utc_end = utc_start + timedelta(seconds=duration_sec)

    with open(gpx_path, "r", encoding="utf-8") as f:
        gpx = gpxpy.parse(f)

    # Збираємо точки через gpxpy (парсинг), але зберігаємо вручну (XML)
    total_points = 0
    kept_points_list = []

    for track in gpx.tracks:
        for segment in track.segments:
            for point in segment.points:
                total_points += 1
                if point.time is None:
                    continue
                pt = point.time.replace(tzinfo=None)
                if utc_start <= pt <= utc_end:
                    kept_points_list.append(point)

    kept = len(kept_points_list)
    print(f"GPX points total: {total_points}")
    print(f"Points kept:  {kept} "
          f"({utc_start.strftime('%H:%M:%S')} - {utc_end.strftime('%H:%M:%S')} UTC)")

    if kept == 0:
        print("WARNING: no points found in this time range!")
        all_times = []
        for track in gpx.tracks:
            for segment in track.segments:
                for point in segment.points:
                    if point.time:
                        all_times.append(point.time.replace(tzinfo=None))
        if all_times:
            print(f"GPX covers: {min(all_times).strftime('%Y-%m-%d %H:%M:%S')} "
                  f"- {max(all_times).strftime('%Y-%m-%d %H:%M:%S')} UTC")
        return 0, []

    # Зберігаємо вручну — чистий GPX без gpxpy namespace-артефактів
    track_name = gpx.tracks[0].name if gpx.tracks else "Trimmed track"
    track_type = gpx.tracks[0].type if gpx.tracks else "cycling"
    _write_gpx_xml(kept_points_list, track_name, track_type, output_path)

    print(f"GPX saved: {output_path}")
    return kept, kept_points_list


def _write_gpx_xml(points, track_name, track_type, output_path):
    # Записуємо GPX вручну — без gpxpy namespace-артефактів.
    # Тільки lat/lon/ele/time — саме що потрібно Street View Studio.
    out = []
    out.append('<?xml version="1.0" encoding="UTF-8"?>')
    out.append('<gpx version="1.1" creator="gpx_video_sync"')
    out.append('  xmlns="http://www.topografix.com/GPX/1/1"')
    out.append('  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"')
    out.append('  xsi:schemaLocation="http://www.topografix.com/GPX/1/1 http://www.topografix.com/GPX/1/1/gpx.xsd">')
    out.append('  <trk>')
    out.append('    <name>' + _esc(track_name) + '</name>')
    out.append('    <type>' + _esc(track_type) + '</type>')
    out.append('    <trkseg>')
    for p in points:
        t = p.time.strftime('%Y-%m-%dT%H:%M:%SZ')
        out.append('      <trkpt lat="' + f'{p.latitude:.7f}' + '" lon="' + f'{p.longitude:.7f}' + '">')
        if p.elevation is not None:
            out.append('        <ele>' + f'{p.elevation:.1f}' + '</ele>')
        out.append('        <time>' + t + '</time>')
        out.append('      </trkpt>')
    out.append('    </trkseg>')
    out.append('  </trk>')
    out.append('</gpx>')
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(out) + '\n')


def _esc(s):
    return (s or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def fix_video_time_exiftool(video_path, utc_start):
    if not check_tool("exiftool"):
        return False
    time_str = utc_start.strftime("%Y:%m:%d %H:%M:%S")
    cmd = [
        "exiftool",
        "-charset", "filename=UTF8",
        f"-CreateDate={time_str}",
        f"-ModifyDate={time_str}",
        f"-TrackCreateDate={time_str}",
        f"-TrackModifyDate={time_str}",
        f"-MediaCreateDate={time_str}",
        f"-MediaModifyDate={time_str}",
        "-overwrite_original",
        video_path
    ]
    print(f"exiftool: time -> {time_str} UTC")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, check=True)
        print(f"OK: {result.stdout.strip()}")
        return True
    except subprocess.CalledProcessError as e:
        print(f"ERROR exiftool: {e.stderr}")
        return False


def fix_mp4_atoms(video_path, utc_start):
    if not check_tool("ffmpeg"):
        return False
    time_iso = utc_start.strftime("%Y-%m-%dT%H:%M:%SZ")
    base, ext = os.path.splitext(video_path)
    tmp_path = base + "_tmp" + ext
    cmd = [
        "ffmpeg", "-y",
        "-i", video_path,
        "-c", "copy",
        "-map_metadata", "0",
        "-metadata", f"creation_time={time_iso}",
        "-metadata", f"com.apple.quicktime.creationdate={time_iso}",
        "-movflags", "use_metadata_tags+faststart",
        tmp_path
    ]
    print(f"ffmpeg: creation_time -> {time_iso}  (please wait...)")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            print(f"ERROR ffmpeg:\n{result.stderr[-600:]}")
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            return False
        os.replace(tmp_path, video_path)
        print("OK: MP4 atoms fixed")
        return True
    except Exception as e:
        print(f"ERROR ffmpeg: {e}")
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        return False


def verify_video_time(video_path):
    if not check_tool("exiftool"):
        return
    cmd = ["exiftool", "-CreateDate", "-TrackCreateDate", "-MediaCreateDate", video_path]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode == 0:
        print("\nFinal video timestamps:")
        for line in result.stdout.strip().splitlines():
            print(f"  {line}")


def _pick_file(title, filetypes):
    """Відкриває системний діалог вибору файлу. Якщо tkinter недоступний — вводимо вручну."""
    if TK_AVAILABLE:
        root = tk.Tk()
        root.withdraw()          # ховаємо порожнє вікно tk
        root.attributes("-topmost", True)  # діалог поверх всіх вікон
        path = filedialog.askopenfilename(title=title, filetypes=filetypes)
        root.destroy()
        if path:
            print(f"{title}: {path}")
            return path
        else:
            print("No file selected, enter path manually:")
    return input(f"{title}: ").strip().strip('"')



def main():
    parser = argparse.ArgumentParser(
        description="Синхронізація відео Insta360 X3 з GPX для Street View Studio"
    )
    parser.add_argument("--video")
    parser.add_argument("--gpx")
    parser.add_argument("--start")
    parser.add_argument("--duration")
    parser.add_argument("--output-gpx")
    parser.add_argument("--no-fix-video", action="store_true")
    parser.add_argument("--verify-only", action="store_true")

    args = parser.parse_args()

    print("=" * 57)
    print("  GPX + Video Sync for Street View Studio")
    print("  Insta360 X3 / Strava GPX / Windows")
    print("=" * 57)

    video_path = args.video or _pick_file(
        "Select video file (.mp4)",
        [("MP4 відео", "*.mp4"), ("Всі файли", "*.*")]
    )
    gpx_path = args.gpx or _pick_file(
        "Select GPX track (Strava)",
        [("GPX трек", "*.gpx"), ("Всі файли", "*.*")]
    )
    start_str = args.start or input('\nRecording start (Kyiv local time, "YYYY-MM-DD HH:MM:SS"): ').strip()

    if not os.path.exists(video_path):
        print(f"ERROR: Video not found: {video_path}"); sys.exit(1)
    if not os.path.exists(gpx_path):
        print(f"ERROR: GPX not found: {gpx_path}"); sys.exit(1)

    if args.verify_only:
        verify_video_time(video_path)
        return

    print()
    try:
        utc_start = local_to_utc(start_str)
    except ValueError as e:
        print(f"ERROR: Invalid time format: {e}"); sys.exit(1)

    if args.duration:
        duration_sec = parse_duration(args.duration)
        m, s = divmod(int(duration_sec), 60)
        print(f"Duration (manual): {m}min {s:02d}sec")
    else:
        duration_sec = get_video_duration(video_path)
        if duration_sec is None:
            dur_str = input("Enter duration manually (MM:SS): ").strip()
            duration_sec = parse_duration(dur_str)

    print()
    video_dir  = os.path.dirname(os.path.abspath(video_path))
    video_name = os.path.splitext(os.path.basename(video_path))[0]
    output_gpx = args.output_gpx or os.path.join(video_dir, f"{video_name}.gpx")

    kept, gpx_points = trim_gpx(gpx_path, utc_start, duration_sec, output_gpx)

    if kept == 0:
        print("\nGPX is empty — check the start time and try again.")
        sys.exit(1)

    # Video time: ffmpeg first (atoms), then exiftool (EXIF tags)
    # This order ensures MediaCreateDate is correct UTC
    if not args.no_fix_video:
        print()
        fix_mp4_atoms(video_path, utc_start)
        print()
        fix_video_time_exiftool(video_path, utc_start)


    # Фінальна перевірка
    if not args.no_fix_video:
        verify_video_time(video_path)

    print("\n" + "=" * 57)
    print("Done! Upload to Street View Studio:")
    print(f"  Video: {video_path}")
    print(f"  GPX:   {output_gpx}")
    print()
    print("In Street View Studio: click '⋮' → 'Upload GPX file'")
    print("=" * 57)


if __name__ == "__main__":
    main()
