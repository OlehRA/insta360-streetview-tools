"""
camm_injector.py — Embedding a GPS track into MP4 video (CAMM format)
=====================================================================
CAMM (Camera Motion Metadata Spec) — Google's standard for GPS data in video.
Street View Studio reads this format directly from embedded tracks.

Reference: https://developers.google.com/streetview/publish/camm-spec

Used together with gpx_video_sync.py — do not run separately.
"""

import struct
import subprocess
import os
import shutil
from datetime import datetime, timezone


# ── CAMM packet type 5: GPS (lat/lon/alt) ────────────────────────────────────
# Structure of CAMM type 5 packet:
#   uint16  packet_type  = 5
#   uint16  reserved     = 0
#   double  latitude     (degrees)
#   double  longitude    (degrees)
#   double  altitude     (meters)
CAMM_HEADER_TYPE5 = struct.Struct("<HH")   # little-endian: type=5, reserved=0
CAMM_GPS_DATA     = struct.Struct("<ddd")  # lat, lon, alt


def build_camm_packet(lat, lon, alt):
    """Builds a single CAMM type-5 packet (28 bytes)."""
    header = CAMM_HEADER_TYPE5.pack(5, 0)
    data   = CAMM_GPS_DATA.pack(lat, lon, alt)
    return header + data


def build_camm_track(points, duration_sec):
    """
    Builds a binary CAMM track from a list of points.

    points: list of dict {time_offset_sec: float, lat, lon, alt}
    duration_sec: total video duration

    Returns: (binary_data, sample_durations_ms, sample_sizes)
    """
    if not points:
        return None, None, None

    packets = []
    durations = []  # duration of each sample in timescale units (1000)

    for i, pt in enumerate(points):
        pkt = build_camm_packet(pt["lat"], pt["lon"], pt["alt"])
        packets.append(pkt)

        # Duration of this sample = until the next point (or until the end)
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
    """Sample-to-Time box: list of sample durations."""
    # Run-length encode consecutive identical durations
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
    """Sample-to-Chunk box: one sample per chunk."""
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
    """Sample Description box for CAMM."""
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
    # dref with a single url entry
    url_entry = write_uint32_be(12) + b"url " + b"\x00\x00\x00\x01"
    dref = write_uint32_be(8 + 8 + len(url_entry)) + b"dref" + b"\x00\x00\x00\x00" + write_uint32_be(1) + url_entry
    dinf = write_uint32_be(8 + len(dref)) + b"dinf" + dref
    return dinf
