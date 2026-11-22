"""Zero-copy window/monitor capture -> Intel Quick Sync, shared by the bridge and the VR browser server.

Today's chain copies every captured frame from the GPU to the CPU and back:
    gfxcapture -> hwdownload,format=bgra -> CPU scale/convert -> h264_qsv
This keeps the frames on the Intel GPU the whole way:
    gfxcapture (on the Intel D3D11 device) -> hwmap to QSV [-> vpp_qsv resize] -> h264_qsv
Measured 2026-11-21 (1600x720 game window, 10 s): ffmpeg CPU 13.2 s -> 1.4 s, same 58-59 fps.
See docs/PERF_REVIEW.md.

Gotchas found while testing:
- gfxcapture only uses the device we give it when it runs inside -filter_complex. As a "-f lavfi"
  input it makes its own D3D11 device and the QSV mapping fails.
- The device must be the Intel adapter. Its index depends on the machine (here 1; 0 is the MX130),
  so it is probed once with a 1-frame test.
- The encoder flags RGB input as full range although the data is limited range, which washes out
  the blacks on the phone. The h264_metadata bitstream filter corrects the flag.
"""
from __future__ import annotations

import subprocess

_ADAPTER: dict[str, int | None] = {}
NO_WINDOW = 0x08000000 if hasattr(subprocess, "CREATE_NO_WINDOW") else 0

# Output option that fixes the colour-range flag (put it next to the encoder options)
RANGE_FIX = ["-bsf:v", "h264_metadata=video_full_range_flag=0"]


def intel_adapter(ffmpeg: str) -> int | None:
    """Index of the D3D11 adapter that can open a Quick Sync session, or None. Cached per ffmpeg."""
    if ffmpeg in _ADAPTER:
        return _ADAPTER[ffmpeg]
    found = None
    for i in range(4):
        cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-init_hw_device", f"d3d11va=d3d:{i}",
               "-init_hw_device", "qsv=qs@d3d", "-f", "lavfi", "-i", "nullsrc=s=64x64",
               "-frames:v", "1", "-f", "null", "-"]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=10, creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if r.returncode == 0:
            found = i
            break
    _ADAPTER[ffmpeg] = found
    return found


def zero_copy_input(ffmpeg: str, gfxcapture: str, max_width: int | None = None,
                    size: tuple[int, int] | None = None) -> list[str] | None:
    """ffmpeg arguments that capture `gfxcapture` (the filter with its options, e.g.
    "gfxcapture=hwnd=123:capture_cursor=0:max_framerate=60") and hand QSV frames to the encoder.
    max_width = shrink wider sources (keeps the aspect); size = resize to exactly (w, h), on the GPU.
    None if no Intel Quick Sync adapter is found (use the old chain then)."""
    idx = intel_adapter(ffmpeg)
    if idx is None:
        return None
    chain = f"{gfxcapture},hwmap=derive_device=qsv,format=qsv"
    if size:
        chain += f",vpp_qsv=w={size[0]}:h={size[1]}"
    elif max_width:
        chain += f",vpp_qsv=w=min({max_width}\\,iw)"
    return ["-init_hw_device", f"d3d11va=d3d:{idx}", "-init_hw_device", "qsv=qs@d3d",
            "-filter_hw_device", "d3d", "-filter_complex", chain]
