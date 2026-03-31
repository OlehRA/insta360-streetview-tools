"""
camm_injector.py — Вшивання GPS-треку у MP4 відео (формат CAMM)
================================================================
CAMM (Camera Motion Metadata Spec) — стандарт Google для GPS у відео.
Street View Studio читає саме його з вшитого треку.

Посилання: https://developers.google.com/streetview/publish/camm-spec

Використовується з gpx_video_sync.py — не запускати окремо.
"""

import struct
import subprocess
import os
import shutil
from datetime import datetime, timezone


# ── CAMM packet type 5: GPS (lat/lon/alt) ────────────────────────────────────
# Структура пакету CAMM type 5:
#   uint16  packet_type  = 5
#   uint16  reserved     = 0
#   double  latitude     (degrees)
#   double  longitude    (degrees)
#   double  altitude     (meters)
CAMM_HEADER_TYPE5 = struct.Struct("<HH")   # little-endian: type=5, reserved=0
CAMM_GPS_DATA     = struct.Struct("<ddd")  # lat, lon, alt


def build_camm_packet(lat, lon, alt):
    """Будує один CAMM type-5 пакет (28 байт)."""
    header = CAMM_HEADER_TYPE5.pack(5, 0)
    data   = CAMM_GPS_DATA.pack(lat, lon, alt)
    return header + data


def build_camm_track(points, duration_sec):
    """
    Будує бінарний CAMM трек із списку точок.

    points: список dict {time_offset_sec: float, lat, lon, alt}
    duration_sec: загальна тривалість відео

    Повертає: (binary_data, sample_durations_ms, sample_sizes)
    """
    if not points:
        return None, None, None

    packets = []
    durations = []  # тривалість кожного семплу в одиницях timescale (1000)

    for i, pt in enumerate(points):
        pkt = build_camm_packet(pt["lat"], pt["lon"], pt["alt"])
        packets.append(pkt)

        # Тривалість цього семплу = до наступної точки (або до кінця)
        if i < len(points) - 1:
            dur = points[i + 1]["time_offset_sec"] - pt["time_offset_sec"]
        else:
            dur = duration_sec - pt["time_offset_sec"]

        durations.append(max(1, int(round(dur * 1000))))  # ms (timescale=1000)

    binary_data = b"".join(packets)
    sizes = [len(pkt) for pkt in packets]

    return binary_data, durations, sizes


def write_uint32_be(v):
    return struct.pack(">I", v)

def write_uint16_be(v):
    return struct.pack(">H", v)

def write_str(s):
    return s.encode("latin-1") + b"\x00"


def build_stts(durations):
    """Sample-to-Time box: список тривалостей семплів."""
    # Стискаємо consecutive однакові тривалості
    runs = []
    for d in durations:
        if runs and runs[-1][1] == d:
            runs[-1][0] += 1
        else:
            runs.append([1, d])

    entries = b"".join(
        write_uint32_be(count) + write_uint32_be(dur) for count, dur in runs
    )
    body = (
        b"\x00\x00\x00\x00"          # version + flags
        + write_uint32_be(len(runs))  # entry count
        + entries
    )
    size = 8 + len(body)
    return write_uint32_be(size) + b"stts" + body


def build_stsz(sizes):
    """Sample Size box."""
    body = (
        b"\x00\x00\x00\x00"           # version + flags
        + write_uint32_be(0)           # sample size = 0 (variable)
        + write_uint32_be(len(sizes))  # sample count
        + b"".join(write_uint32_be(s) for s in sizes)
    )
    size = 8 + len(body)
    return write_uint32_be(size) + b"stsz" + body


def build_stco(offsets):
    """Chunk Offset box."""
    body = (
        b"\x00\x00\x00\x00"
        + write_uint32_be(len(offsets))
        + b"".join(write_uint32_be(o) for o in offsets)
    )
    size = 8 + len(body)
    return write_uint32_be(size) + b"stco" + body


def build_stsc(n_chunks):
    """Sample-to-Chunk box: один семпл на чанк."""
    body = (
        b"\x00\x00\x00\x00"
        + write_uint32_be(1)      # 1 entry
        + write_uint32_be(1)      # first chunk = 1
        + write_uint32_be(1)      # samples per chunk = 1
        + write_uint32_be(1)      # sample description index = 1
    )
    size = 8 + len(body)
    return write_uint32_be(size) + b"stsc" + body


def build_stsd_camm():
    """Sample Description box для CAMM."""
    # camm sample entry
    camm_entry = (
        b"\x00\x00\x00\x00\x00\x00"  # reserved (6 bytes)
        + write_uint16_be(1)          # data reference index
    )
    camm_box = write_uint32_be(8 + len(camm_entry)) + b"camm" + camm_entry

    body = (
        b"\x00\x00\x00\x00"   # version + flags
        + write_uint32_be(1)  # entry count
        + camm_box
    )
    size = 8 + len(body)
    return write_uint32_be(size) + b"stsd" + body


def build_dinf():
    """Data Information box."""
    # dref з одним url entry
    url_entry = write_uint32_be(12) + b"url " + b"\x00\x00\x00\x01"
    dref = write_uint32_be(8 + 8 + len(url_entry)) + b"dref" + b"\x00\x00\x00\x00" + write_uint32_be(1) + url_entry
    dinf = write_uint32_be(8 + len(dref)) + b"dinf" + dref
    return dinf


def build_minf_camm(stbl):
    """Media Information box для CAMM."""
    # nmhd — null media header
    nmhd = write_uint32_be(12) + b"nmhd" + b"\x00\x00\x00\x00"
    dinf = build_dinf()
    body = nmhd + dinf + stbl
    return write_uint32_be(8 + len(body)) + b"minf" + body


def build_mdhd(duration_ms, creation_time_unix):
    """Media Header box."""
    # timescale = 1000 (ms)
    # Час у секундах від 1904-01-01 (QuickTime epoch)
    QT_EPOCH_OFFSET = 2082844800
    qt_time = int(creation_time_unix) + QT_EPOCH_OFFSET

    body = (
        b"\x00\x00\x00\x00"           # version + flags
        + write_uint32_be(qt_time)    # creation time
        + write_uint32_be(qt_time)    # modification time
        + write_uint32_be(1000)       # timescale = 1000 (ms)
        + write_uint32_be(duration_ms)
        + write_uint16_be(0x55C4)     # language = 'und'
        + write_uint16_be(0)          # pre_defined
    )
    return write_uint32_be(8 + len(body)) + b"mdhd" + body


def build_hdlr_camm():
    """Handler Reference box для CAMM."""
    component_name = b"CameraMetadataMotionHandler\x00"
    body = (
        b"\x00\x00\x00\x00"  # version + flags
        + b"\x00\x00\x00\x00"  # pre_defined
        + b"camm"              # handler type
        + b"\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"  # reserved
        + component_name
    )
    return write_uint32_be(8 + len(body)) + b"hdlr" + body


def build_tkhd(track_id, duration_ms, creation_time_unix):
    """Track Header box."""
    QT_EPOCH_OFFSET = 2082844800
    qt_time = int(creation_time_unix) + QT_EPOCH_OFFSET
    body = (
        b"\x00\x00\x00\x03"           # version=0, flags=3 (enabled+in_movie)
        + write_uint32_be(qt_time)    # creation time
        + write_uint32_be(qt_time)    # modification time
        + write_uint32_be(track_id)   # track ID
        + write_uint32_be(0)          # reserved
        + write_uint32_be(duration_ms)
        + b"\x00" * 8                 # reserved
        + write_uint16_be(0)          # layer
        + write_uint16_be(0)          # alternate group
        + write_uint16_be(0)          # volume
        + write_uint16_be(0)          # reserved
        + b"\x00\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"  # matrix
        + b"\x00\x00\x00\x00\x00\x01\x00\x00\x00\x00\x00\x00"
        + b"\x00\x00\x00\x00\x00\x00\x00\x00\x40\x00\x00\x00"
        + write_uint32_be(0)          # width
        + write_uint32_be(0)          # height
    )
    return write_uint32_be(8 + len(body)) + b"tkhd" + body


def inject_camm_track(video_path, gpx_points, utc_start, duration_sec):
    """
    Головна функція: вшиває CAMM GPS-трек у MP4 файл.

    gpx_points: список gpxpy.GPXTrackPoint
    utc_start: datetime UTC початку відео
    duration_sec: тривалість відео в секундах

    Повертає True при успіху.
    """
    if not gpx_points:
        print("⚠️  CAMM: немає точок для вшивання")
        return False

    # ── 1. Конвертуємо GPX точки у відносні offset ───────────────────────────
    start_ts = utc_start.replace(tzinfo=None)
    pts = []
    for p in gpx_points:
        pt_time = p.time.replace(tzinfo=None)
        offset = (pt_time - start_ts).total_seconds()
        if 0 <= offset <= duration_sec:
            pts.append({
                "time_offset_sec": offset,
                "lat": p.latitude,
                "lon": p.longitude,
                "alt": p.elevation if p.elevation is not None else 0.0,
            })

    if not pts:
        print("⚠️  CAMM: точки не потрапили в діапазон відео")
        return False

    print(f"📡 CAMM: вшиваємо {len(pts)} GPS-точок у відео...")

    # ── 2. Будуємо бінарні дані CAMM ─────────────────────────────────────────
    binary_data, durations, sizes = build_camm_track(pts, duration_sec)
    duration_ms = int(duration_sec * 1000)
    creation_unix = utc_start.timestamp()

    # ── 3. Зчитуємо оригінальний MP4 ─────────────────────────────────────────
    base, ext = os.path.splitext(video_path)
    tmp_path = base + "_camm_tmp" + ext

    with open(video_path, "rb") as f:
        original_data = f.read()

    # ── 4. Знаходимо moov і визначаємо кількість треків ──────────────────────
    # Шукаємо кількість trak box у moov щоб призначити наступний track_id
    moov_pos = original_data.find(b"moov")
    if moov_pos < 4:
        print("❌ CAMM: не знайдено moov box у відео")
        return False

    track_count = original_data.count(b"trak")
    new_track_id = track_count + 1

    # ── 5. Будуємо CAMM trak box ──────────────────────────────────────────────
    # Розміщення CAMM даних буде в кінці файлу (після всього)
    camm_data_offset_placeholder = 0  # заповнимо після розрахунку

    stsd = build_stsd_camm()
    stts = build_stts(durations)
    stsz = build_stsz(sizes)
    stsc = build_stsc(len(pts))

    # Спочатку рахуємо розмір всього що буде перед camm_data
    # щоб визначити правильний offset
    # stco з placeholder
    stco_placeholder = build_stco([0] * len(pts))

    stbl = (
        write_uint32_be(8 + len(stsd) + len(stts) + len(stsz) + len(stsc) + len(stco_placeholder))
        + b"stbl"
        + stsd + stts + stsz + stsc + stco_placeholder
    )

    minf = build_minf_camm(stbl)
    mdhd = build_mdhd(duration_ms, creation_unix)
    hdlr = build_hdlr_camm()

    mdia_body = mdhd + hdlr + minf
    mdia = write_uint32_be(8 + len(mdia_body)) + b"mdia" + mdia_body

    tkhd = build_tkhd(new_track_id, duration_ms, creation_unix)
    trak_body = tkhd + mdia
    trak = write_uint32_be(8 + len(trak_body)) + b"trak" + trak_body

    # ── 6. Новий moov = старий moov + наш trak ───────────────────────────────
    # Знаходимо розмір старого moov
    moov_size = struct.unpack(">I", original_data[moov_pos - 4: moov_pos])[0]
    moov_start = moov_pos - 4
    moov_end = moov_start + moov_size
    old_moov = original_data[moov_start:moov_end]

    # Дані до moov і після moov
    before_moov = original_data[:moov_start]
    after_moov = original_data[moov_end:]

    # CAMM бінарні дані будуть в кінці файлу
    # Файл: [before_moov] [new_moov] [after_moov] [camm_binary]
    new_moov_size_estimate = len(old_moov) + len(trak)
    camm_data_start = len(before_moov) + new_moov_size_estimate + len(after_moov)

    # Перераховуємо stco з правильними офсетами (по одному семплу на чанк)
    offsets = []
    offset = camm_data_start
    for size in sizes:
        offsets.append(offset)
        offset += size

    stco_real = build_stco(offsets)

    # Перебудовуємо stbl з правильним stco
    stbl = (
        write_uint32_be(8 + len(stsd) + len(stts) + len(stsz) + len(stsc) + len(stco_real))
        + b"stbl"
        + stsd + stts + stsz + stsc + stco_real
    )
    minf = build_minf_camm(stbl)
    mdia_body = mdhd + hdlr + minf
    mdia = write_uint32_be(8 + len(mdia_body)) + b"mdia" + mdia_body
    trak_body = tkhd + mdia
    trak = write_uint32_be(8 + len(trak_body)) + b"trak" + trak_body

    new_moov = write_uint32_be(len(old_moov) + len(trak)) + b"moov" + old_moov[8:] + trak

    # ── 7. Записуємо новий файл ───────────────────────────────────────────────
    with open(tmp_path, "wb") as f:
        f.write(before_moov)
        f.write(new_moov)
        f.write(after_moov)
        f.write(binary_data)

    os.replace(tmp_path, video_path)
    print(f"✅ CAMM GPS-трек вшито ({len(binary_data)} байт, {len(pts)} точок)")
    return True
