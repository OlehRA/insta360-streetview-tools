"""
setup.py — Автоматичне встановлення залежностей для gpx_video_sync
===================================================================
Запускати один раз перед першим використанням основного скрипта.

Що робить:
  1. Перевіряє/встановлює pip-пакети: gpxpy, pytz
  2. Перевіряє наявність exiftool у PATH (підказує де скачати)
  3. Перевіряє наявність ffmpeg/ffprobe у PATH (підказує де скачати)

Використання:
  python setup.py
"""

import subprocess
import sys
import shutil
import os

# ── кольори для Windows (працює в PowerShell / Windows Terminal) ──────────────
def green(s):  return f"\033[92m{s}\033[0m"
def red(s):    return f"\033[91m{s}\033[0m"
def yellow(s): return f"\033[93m{s}\033[0m"
def bold(s):   return f"\033[1m{s}\033[0m"


def enable_ansi():
    """Вмикає ANSI-коди в Windows cmd/PowerShell якщо потрібно."""
    if sys.platform == "win32":
        os.system("")  # трюк для активації ANSI у старих cmd


def check_python_version():
    v = sys.version_info
    if v.major < 3 or (v.major == 3 and v.minor < 8):
        print(red(f"❌ Python {v.major}.{v.minor} — requires 3.8+"))
        sys.exit(1)
    print(green(f"✅ Python {v.major}.{v.minor}.{v.micro}"))


def install_pip_packages():
    packages = {
        "gpxpy": "gpxpy",
        "pytz":  "pytz",
    }
    print(bold("\n📦 Python packages (pip):"))
    all_ok = True
    for import_name, pip_name in packages.items():
        try:
            __import__(import_name)
            print(green(f"   ✅ {pip_name} — already installed"))
        except ImportError:
            print(f"   ⏳ Installing {pip_name}...")
            result = subprocess.run(
                [sys.executable, "-m", "pip", "install", pip_name],
                capture_output=True, text=True
            )
            if result.returncode == 0:
                print(green(f"   ✅ {pip_name} — installed"))
            else:
                print(red(f"   ❌ {pip_name} — installation failed"))
                print(f"      {result.stderr.strip()[:200]}")
                all_ok = False
    return all_ok


def check_external_tool(name, download_url, hint=""):
    path = shutil.which(name)
    if path:
        # Спробуємо дізнатись версію
        try:
            r = subprocess.run([name, "-version"], capture_output=True, text=True, timeout=5)
            version_line = r.stdout.splitlines()[0] if r.stdout else ""
        except Exception:
            version_line = ""
        short = version_line[:60] + ("…" if len(version_line) > 60 else "")
        print(green(f"   ✅ {name} found: {path}"))
        if short:
            print(f"      {short}")
        return True
    else:
        print(red(f"   ❌ {name} — NOT found in PATH"))
        print(yellow(f"      Download from: {download_url}"))
        if hint:
            print(yellow(f"      {hint}"))
        return False


def check_exiftool():
    path = shutil.which("exiftool")
    if path:
        try:
            r = subprocess.run(["exiftool", "-ver"], capture_output=True, text=True, timeout=5)
            ver = r.stdout.strip()
        except Exception:
            ver = "?"
        print(green(f"   ✅ exiftool v{ver} found: {path}"))
        return True
    else:
        print(red("   ❌ exiftool — NOT found in PATH"))
        print(yellow("      Download from: https://exiftool.org/"))
        print(yellow("      → Unzip exiftool(-k).exe → rename to exiftool.exe"))
        print(yellow("      → Place in C:\\Windows\\ or add folder to PATH"))
        return False


def final_summary(results):
    print("\n" + "=" * 55)
    print(bold("  Dependency check summary"))
    print("=" * 55)
    all_ok = all(results.values())
    for name, ok in results.items():
        status = green("✅ OK") if ok else red("❌ Потрібна увага")
        print(f"  {name:<20} {status}")
    print()
    if all_ok:
        print(green("🎉 All good! You can run gpx_video_sync.py"))
    else:
        print(yellow("⚠️  Fix the issues above, then run setup.py again."))
    print("=" * 55)


def main():
    enable_ansi()
    print("=" * 55)
    print(bold("  Setup — GPX Video Sync for Street View Studio"))
    print("=" * 55)

    results = {}

    # Python версія
    print(bold("\n🐍 Python:"))
    check_python_version()

    # pip пакети
    results["gpxpy + pytz"] = install_pip_packages()

    # Зовнішні інструменти
    print(bold("\n🔧 External tools:"))
    results["exiftool"] = check_exiftool()
    results["ffmpeg"] = check_external_tool(
        "ffmpeg",
        "https://www.gyan.dev/ffmpeg/builds/",
        "Скачайте ffmpeg-release-essentials.zip → bin\\ffmpeg.exe → C:\\Windows\\"
    )
    results["ffprobe"] = check_external_tool(
        "ffprobe",
        "https://www.gyan.dev/ffmpeg/builds/",
        "ffprobe.exe іде в комплекті з ffmpeg (та сама папка bin\\)"
    )

    final_summary(results)


if __name__ == "__main__":
    main()
