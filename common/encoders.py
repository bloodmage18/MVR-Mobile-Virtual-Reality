"""H.264 encoder auto-detect, shared by the bridge and the VR browser server (2026-12-05).

Everything was built on Intel Quick Sync (this laptop's UHD 620). On a machine without it (NVIDIA- or
AMD-only, or a desktop with the Intel graphics switched off) the bridge failed outright and the server fell
back to CPU x264. This module finds which hardware encoders actually work and gives each one low-latency
settings:

    qsv   (Intel Quick Sync)        tested on this laptop
    nvenc (NVIDIA, GTX 600+/RTX)    settings from the ffmpeg docs; NOT testable here (the MX130 has no NVENC)
    amf   (AMD)                     settings from the ffmpeg docs; NOT testable here
    mf    (Windows Media Foundation: whichever GPU the machine has)   tested here (it uses the Intel MFT)
    x264  (CPU)                     always last

Each candidate encodes 5 test frames once per process (about 1-2 s in all); only those that succeed are
used. An encoder whose options are wrong therefore just drops out of the list instead of breaking a stream.

CRP_ENCODERS=mf,x264 (environment variable) limits and orders the list, e.g. to see how a machine without
Quick Sync behaves.
"""
from __future__ import annotations

import os
import subprocess
import threading

ORDER = ["qsv", "nvenc", "amf", "mf", "x264"]
CODEC = {"qsv": "h264_qsv", "nvenc": "h264_nvenc", "amf": "h264_amf", "mf": "h264_mf", "x264": "libx264"}
NAMES = {"qsv": "Intel Quick Sync", "nvenc": "NVIDIA NVENC", "amf": "AMD AMF",
         "mf": "Windows Media Foundation", "x264": "CPU (x264)"}
HARDWARE = {"qsv", "nvenc", "amf", "mf"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_cache: dict[str, list[str]] = {}
_lock = threading.Lock()


def pix_fmt(enc: str) -> str:
    """The pixel format the encoder wants as input (the filter chain ends with format=<this>)."""
    return "yuv420p" if enc == "x264" else "nv12"


def args(enc: str, gop: int, bitrate: str, profile: str = "main", latency: bool = True) -> list[str]:
    """Encoder options. latency=True: live streams (no B-frames, no lookahead, constant bitrate);
    latency=False: file conversion (same, but the encoder may use more quality)."""
    g = ["-g", str(gop), "-bf", "0"]
    if enc == "qsv":
        a = ["-c:v", "h264_qsv", "-preset", "veryfast", "-profile:v", profile, *g, "-b:v", bitrate, "-maxrate", bitrate]
        return a + (["-async_depth", "1"] if latency else [])
    if enc == "nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p1" if latency else "p4", "-tune", "ull" if latency else "hq",
                "-profile:v", profile, "-rc", "cbr", *(["-zerolatency", "1"] if latency else []), *g,
                "-b:v", bitrate, "-maxrate", bitrate, "-bufsize", bitrate]
    if enc == "amf":
        return ["-c:v", "h264_amf", "-usage", "ultralowlatency" if latency else "transcoding",
                "-quality", "speed" if latency else "balanced", "-profile:v", profile, "-rc", "cbr", *g,
                "-b:v", bitrate, "-maxrate", bitrate]
    if enc == "mf":
        # hw_encoding: never fall back to Microsoft's software encoder (that is what x264 is for);
        # display_remoting: Windows' low-latency mode for screen content. Gives Constrained Baseline.
        return ["-c:v", "h264_mf", "-hw_encoding", "1", "-scenario", "display_remoting" if latency else "default",
                "-rate_control", "cbr", *g, "-b:v", bitrate]
    return ["-c:v", "libx264", "-preset", "ultrafast" if latency else "veryfast",
            *(["-tune", "zerolatency"] if latency else []), "-profile:v", profile, *g,
            "-b:v", bitrate, "-maxrate", bitrate, "-bufsize", bitrate]


def _works(ffmpeg: str, enc: str) -> bool:
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30",
           "-frames:v", "5", "-vf", f"format={pix_fmt(enc)}", *args(enc, 30, "2M"), "-f", "null", "-"]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=15, creationflags=NO_WINDOW).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def available(ffmpeg: str) -> list[str]:
    """Working encoders, best first (x264 is always last if ffmpeg has it). Probed once per ffmpeg."""
    with _lock:
        if ffmpeg in _cache:
            return _cache[ffmpeg]
        want = [e.strip() for e in os.environ.get("CRP_ENCODERS", "").split(",") if e.strip() in CODEC] or ORDER
        found = [e for e in want if _works(ffmpeg, e)]
        _cache[ffmpeg] = found
        return found


def describe(found: list[str]) -> str:
    return ", ".join(NAMES[e] for e in found) or "none"
