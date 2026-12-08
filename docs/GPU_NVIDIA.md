# Using the NVIDIA GeForce MX130: findings and tests

**Period:** 2026-11-15 to 2026-11-16 · **Laptop:** i7-8650U, Intel UHD 620 (display + Quick Sync), GeForce MX130 (Optimus, driver 582.28) · **Godot** 4.7 Mobile renderer · **ffmpeg** 9.0.2 · **Level:** `games/school` school level, 1600×720

Evidence tags as in [DEVICES.md](DEVICES.md): **[TEST]** = measured on the laptop with a simulated phone. Nothing here has been checked in the headset yet.

## Summary (updated 2026-11-16 after the driver repair)

- **Root cause:** the NVIDIA driver install was missing its Vulkan registration. Godot therefore could not see the MX130. The `VK_ADD_DRIVER_FILES` workaround made it visible, but without NVIDIA's Optimus present layers, so window capture of the game stalled.
- **Fixed 2026-11-16:** the MX130 was reinstalled from the driver store (section 6). Godot now uses the **MX130 by default**, and plain window capture works.
- The MX130 renders the school level **about 2.2× faster** (125–145 fps vs 55–61 fps).
- **Use the normal flow:** `launchers\play_game.bat` or F5, then `launchers\start_hmd.bat`. It now renders on the MX130 at **~59.5 fps** steady to a fake phone (Intel: ~57). To force Intel, start Godot with `--gpu-index 1`.
- **Direct push** (`launchers\start_hmd_nvidia.bat`, ~60 fps) still works. It adds about one frame of delay, so keep it for later uses such as a hidden game window, or as a fallback if the driver breaks again.
- Sections 1–5 were written **before** the repair. Their capture-stall results and the CPU figures in 4.5 describe that state and are kept as a record.

## 1. Why Intel was used

| # | Cause | Detail | Tag |
|---|---|---|---|
| 1 | **No NVENC** on the MX130 | Hardware H.264 encoding must run on Intel Quick Sync, whichever GPU renders. | [TEST] |
| 2 | **Godot's Vulkan cannot see the MX130** | Driver 582.28 registers OpenGL and *Vulkan SC* for the MX130 but not the normal `VulkanDriverName`. The adapter's registry key has no `VulkanDriverName`, although `nv-vk64.json` exists in the driver folder. So the Vulkan loader lists only the UHD 620, and `--gpu-index 1` does nothing. D3D12 and OpenGL do see the MX130. | [TEST registry, vulkaninfo, Godot log] |
| 3 | **Window capture stalls on MX130-rendered windows** | `gfxcapture` (Windows Graphics Capture) of the game window: Vulkan gave 4 frames in 6 s (about 17 fps with vsync off), D3D12 failed to open, OpenGL gave 1 frame. The same capture of the Intel-rendered game gives 52 fps. | [TEST] |

Other notes:
- `ddagrab` (Desktop Duplication) still fails with "Generic error in an external library" even with `ffmpeg.exe` set to **Power saving** in Windows Graphics settings, so that route is closed. [TEST]
- `nvidia-smi` lists Start menu, Notepad, VS Code, Brave and others on the MX130. That suggests the NVIDIA Control Panel's global preference is "High-performance". [TEST nvidia-smi; setting not opened]

## 2. Making the MX130 visible to Godot

**Workaround (in use, no admin rights):** set `VK_ADD_DRIVER_FILES` to NVIDIA's manifest for the Godot process only.
- `tools/nvidia_vulkan_icd.ps1` finds the manifest from the registry: it takes the folder of the NVIDIA adapter's `OpenGLDriverName` and adds `nv-vk64.json`. This keeps working when a driver update renames the folder.
- With the manifest added, Vulkan lists **#0 = MX130** (Vulkan 1.4.312) and **#1 = UHD 620** (Vulkan 1.3.215). `--gpu-index` now works.

**Proper fix (not done; your decision):** a clean reinstall of the NVIDIA driver (NVIDIA or Dell package) should register `VulkanDriverName`. After that the environment variable is not needed. Check afterwards with `vulkaninfo --summary`, which should list two GPUs.

## 3. Direct push: how it works

```
Godot (MX130) ── texture_get_data_async ──► FramePusher thread ── raw RGBA over TCP 127.0.0.1:9102 ──►
ffmpeg (rawvideo → nv12 → h264_qsv on the UHD 620) ── FLV ──► hmd_bridge.py ── /ws/video ──► phone (unchanged)
```

| Part | File | Notes |
|---|---|---|
| Frame pusher | `games/school/scripts/frame_pusher.gd` (autoload `FramePusher`, listed in Project Settings > Autoload) | Off unless the game is started with `-- --push`, so F5 and `launchers\play_game.bat` are unchanged. It caps the game at `--push-fps` (default 60) and keeps only the newest frame. A sender thread reconnects whenever the bridge starts a new ffmpeg. It prints stats every 5 s. |
| Bridge source | `streaming/hmd_bridge.py --video push [--push-port 9102]` | ffmpeg listens with `-f rawvideo -pix_fmt rgba -video_size 1600x720 -i tcp://127.0.0.1:9102?listen=1`. `--size` must match the game window (1600×720 in both projects). |
| Launcher | `launchers\start_hmd_nvidia.bat` | Sets `VK_ADD_DRIVER_FILES`, starts Godot with `--gpu-index 0 -- --push`, then starts the bridge with `--video push`. Extra arguments go to the bridge (for example `--wifi`, `--encoder x264`). |

The game window still opens and renders. Hiding or minimising it is a later step.

## 4. Tests and results

All tests ran on the school level, 1600×720, with no phone attached. "Fake phone" is a script that opens `/ws/video` like the phone page does and counts the H.264 messages it receives.

### 4.1 Render speed, vsync off [TEST 11-15]

| | MX130 | UHD 620 |
|---|---|---|
| fps | 125–145 | 55–61 |

### 4.2 Frame readback inside Godot [TEST 11-15/16]

| Method | MX130 | UHD 620 |
|---|---|---|
| Blocking `get_viewport().get_texture().get_image()` | ~37 fps (stalls the GPU) | ~21 fps |
| Async `RenderingDevice.texture_get_data_async`, uncapped | ~92 fps, 427 MB/s | 52–61 fps |
| Async, 60 fps cap (what the pusher does) | **60 fps**, 278 MB/s | 44 fps |

**Readback delay:** 27–31 ms on the MX130 (43 ms on Intel), timed from the request in `_process` to the callback. That time includes rendering the frame itself (about 17 ms at 60 fps), so the extra delay is roughly one frame. Setting `rendering_device/vsync/frame_queue_size` to 1, or turning vsync off, made no difference (27–31 ms in every case).

**Picture check:** one pushed frame saved through ffmpeg as a PNG was upright, with correct colours and the side-by-side stereo view.

### 4.3 Encoder stage on its own (game pushing from the MX130 into ffmpeg) [TEST 11-16]

| ffmpeg work | fps |
|---|---|
| Receive only | 58 |
| Receive + CPU convert to NV12 | 60 |
| + `h264_qsv`, `async_depth 1` (bridge settings) | 46 |
| + `h264_qsv`, `async_depth 2` | 45 |
| + `h264_qsv`, `low_power 1` | 48 |
| + `libx264 ultrafast` (CPU) | 60 |
| GPU convert (`hwupload` + `vpp_qsv`) | fails: "Error creating frames_ctx for output pad" |

### 4.4 How much Quick Sync has left (test pattern, encoder flat out) [TEST 11-16]

| While running | QSV fps |
|---|---|
| Nothing | 109 |
| Game on the MX130 | 79 |
| Game on the MX130 + push readback | 91 |
| **Game on the UHD 620 (today's setup)** | **46** |

Rendering on Intel takes more than half of Quick Sync's capacity. The Intel GPU and the CPU also share one 15 W power budget.

### 4.5 Full pipeline through the bridge to the fake phone [TEST 11-16]

| Pipeline | Bridge "sent" fps (each 5 s, after the first) | Fake-phone average (includes ~2 s start-up) | Bitrate | CPU (total) |
|---|---|---|---|---|
| **Today:** Intel render + window capture + QSV | 54.9, 57.6 · repeat: 46.0, 44.4, 44.3 | 50.8 · repeat 41.5 fps | 1.5–1.7 Mbit/s | 98% |
| **NVIDIA** render + push + QSV | 60.0, 60.2 · repeat: 55.2, 55.6, 56.1 | 53.3 · repeat 50.6 fps | 1.8–1.9 Mbit/s | 95% |
| NVIDIA render + push + x264 | 59.8, 58.9 | 59.3 fps (first frame after 0.2 s) | 2.9 Mbit/s | 96% |

- In every mode the first 5 seconds run at about 30 fps while ffmpeg and the encoder warm up.
- A first run of the NVIDIA + QSV pipeline delivered only 30–37 fps. Two later runs gave 55–60 fps. That run was probably still warming up, but treat it as a sign the numbers vary.
- Reconnecting works: a second fake-phone session started a new ffmpeg, the game reconnected by itself, and frames flowed again.
- The CPU is near 100% in every mode. Total CPU includes VS Code, Brave and other open apps, so this is not a clean measurement. The gain from the MX130 is GPU headroom (heavier scenes, higher resolution or MSAA), not lower CPU load.

## 5. Recommendations

1. **Try `launchers\start_hmd_nvidia.bat` in the headset** and compare it with `launchers\start_hmd.bat`: smoothness, delay when turning your head, and laptop heat.
2. **Encoder choice:** keep Quick Sync as the default (less CPU heat over long sessions). Use `launchers\start_hmd_nvidia.bat --encoder x264` if the stream stutters; x264 held 60 fps here, at higher CPU cost.
3. **Spend the MX130's headroom on image quality.** The deferred "jagged visuals" fix (MSAA in the eye SubViewports) now has the GPU budget for it.
4. **NVIDIA Control Panel:** set the global preference to Auto-select and pick the NVIDIA GPU only per app. This saves heat. (Not changed yet; your call.)
5. **Later rounds:**
   - Do the RGBA→NV12 conversion on the GPU (a Godot compute shader, or a working `vpp_qsv` path) to cut CPU and upload bandwidth.
   - Hide the game window so the Intel GPU stops displaying it.
   - Port the pusher to `home_space`.
   - Fix the Vulkan driver registration properly.

## 6. Driver repair (2026-11-16, 21:37) [TEST]

**Diagnosis.** The INF (`nvdmi.inf`, installed as `oem132.inf`) installs this exact device (`PCI\VEN_10DE&DEV_174D&SUBSYS_08161028`, a Dell MX130) with `Section055`. That section applies `nv_commonBase_addreg__01`, which **does** write `VulkanDriverName`, `VulkanDriverNameWoW`, `VulkanImplicitLayers` and `VulkanImplicitLayersWow`. The values were missing from the adapter's registry key, so the original install was incomplete or something removed them later. A reinstall was therefore the right fix.

**What was done** (one elevated script, approved through UAC):
1. Exported the adapter's driver key as a backup (`nvidia_class_key_backup.reg`, in the session scratchpad).
2. `pnputil /remove-device <MX130 instance>`, then `pnputil /scan-devices`. Windows reinstalled 582.28 from the driver store; nothing was downloaded. The device was back to `OK` within about 55 s.
3. Checked the result: the reinstall wrote `VulkanDriverName` itself, so the planned fallback (writing the four values by hand) was not needed.

**Verified afterwards, with no environment variable set:**

| Check | Result |
|---|---|
| `vulkaninfo --summary` | GPU0 MX130 (582.28), GPU1 UHD 620 |
| Godot default device | **MX130** (Vulkan 1.4.312); `--gpu-index 1` gives the UHD 620 |
| Window capture (`gfxcapture` + QSV) of the MX130-rendered game | **53 fps** (was 1–17 fps); Intel-rendered: 56 fps |
| Old workaround (`VK_ADD_DRIVER_FILES`) now | Shows the MX130 **twice**. `tools/nvidia_vulkan_icd.ps1` now prints a path only when the driver is unregistered, so `launchers\start_hmd_nvidia.bat` adds nothing on this machine. |

**Full pipeline to the fake phone after the repair** (25 s each, steady 5-second figures after warm-up, QSV):

| Pipeline | Bridge sent fps | Fake-phone average | CPU (total) |
|---|---|---|---|
| Intel render + window capture | 57.6, 57.5, 56.9 | 55.7 | 32% |
| **MX130 render + window capture** | **59.4, 59.3, 59.8** | **57.8** | 30% |
| MX130 render + direct push | 60.1, 59.9, 60.0 | 57.0 | 30% |

CPU was about 30% here against about 95% on 11-16 before the repair. The earlier figures were taken while other apps were busy, so the CPU numbers in 4.5 are not a fair comparison.

**Updated recommendations:**
1. Test in the headset with the normal flow (`launchers\play_game.bat`, then `launchers\start_hmd.bat`). It now uses the MX130.
2. Spend the MX130's headroom on image quality: MSAA in the eye SubViewports, the deferred "jagged visuals" fix.
3. If a future driver update breaks Vulkan again (`vulkaninfo --summary` shows only Intel), repeat this repair rather than relying on the env-var workaround.
4. Still open: the NVIDIA Control Panel global preference (many desktop apps on the MX130).

## 7. How to repeat the tests

Run these in Git Bash from the project folder. `G` is `Godot_v4.7-stable_win64_console.exe` and `FF` is ffmpeg.

```bash
export VK_ADD_DRIVER_FILES=$(powershell -NoProfile -ExecutionPolicy Bypass -File tools/nvidia_vulkan_icd.ps1 | tr -d '\r')
# which GPU Godot uses
"$G" --path games/school --gpu-index 0 --quit-after 20 | grep "Using Device"
# render speed
"$G" --path games/school --gpu-index 0 --disable-vsync --print-fps --quit-after 900
# push stats (the game prints [push] lines every 5 s)
.venv/Scripts/python streaming/hmd_bridge.py --video push &      # then open the phone page, or a fake phone
"$G" --path games/school --gpu-index 0 -- --push
# Quick Sync headroom
"$FF" -f lavfi -i testsrc2=size=1600x720:rate=60 -t 8 -vf format=nv12 -c:v h264_qsv -preset veryfast -bf 0 -async_depth 1 -b:v 8M -f null -
```
