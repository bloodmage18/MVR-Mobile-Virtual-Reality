# Rendering and speed review

**Date:** 2026-11-21 · **Scope:** the VR browser phone page (`vr_browser_test/web/index.html`), its laptop server (`vr_browser_test/server.py`, `gallery.py` and helpers), and the Godot streaming path (`bridge/`, `hmd.html`) · **Related:** [GPU_NVIDIA.md](GPU_NVIDIA.md), [DEVICES.md](DEVICES.md)

Evidence tags as in DEVICES.md: **[TEST]** = measured on the laptop (simulated phone or isolated browser), **[LOG]** = from `vr_browser_test/perf.log`, **[CODE]** = read in the code and checked, **[EST]** = estimate, not measured.

## Summary

- The **Galaxy A08** is healthy: 90/90 fps in every mode, JavaScript under 2 ms per frame. [LOG]
- The **iPhone 12** in VR video mode slid from 58 to 10 fps over one hotspot session, with JavaScript rising to 25–90 ms per frame. Browser mode stayed at about 30 fps afterwards, which looks like WebKit's 30 fps throttle (heat or Low Power Mode). [LOG]
- The likely code cause is how each video frame is uploaded on Safari (Round 1, item 1). Those sessions ran an older build, so re-test.
- **Laptop CPU** of 63–80% during A08 sessions isn't explained by Brave (under 1%) or the screencast. The perf log didn't record anything else until Round 1 item 5. [LOG]
- The biggest laptop savings were **moving work from the CPU to the Intel GPU**: about 90% less CPU for window and desktop capture, and about 4× less for HEVC transcodes. [TEST]

## Measured state before the review [LOG, perf.log, 2,194 samples]

| Device | Mode | fps (of Hz) | JS ms/frame | p95 frame | Laptop CPU |
|---|---|---|---|---|---|
| Galaxy A08 | browser | 90.0 (90) | 0.5 | 11 ms | 75% |
| Galaxy A08 | vr (video) | 89.8 (90) | 1.2 | 11 ms | 63% |
| Galaxy A08 | screen | 90.0 (90) | 0.5 | 11 ms | 80% |
| iPhone 12, Wi-Fi | browser / vr / screen | 56.8 / 46.0 / 54.5 (60) | 0.5 / 6.9 / 0.1 | 30–31 ms | 33–50% |
| iPhone 12, USB hotspot | browser | 57.9 (60) | 0.7 | 28 ms | 72% |
| iPhone 12, USB hotspot | **vr (video)** | **15.6 (60)** | **28.8** | **110 ms** | 43% |

The 127.0.0.1 rows (headless test runs on the laptop) were left out.

## Round 1 (done 2026-11-21)

| # | Change | Where | Result | Risk and safety net |
|---|---|---|---|---|
| 1 | Safari: upload video and `VideoFrame` pixels with `texImage2D` (GPU-to-GPU) instead of `texSubImage2D` (CPU copy per frame) | `index.html` `uploadTex`, `VTEX` | Not yet measured on the iPhone. Chrome (A08) unchanged. | Low. Auto: `full` on iOS, `sub` elsewhere. `?vtex=full` / `?vtex=sub` force either; perf.log records `vtex`. |
| 1b | Desktop on older WebKit: the frame was closed before its async copy finished | `index.html` desktop decoder | Bug fix | Low |
| 2 | **Zero-copy capture:** the window or monitor capture stays on the Intel GPU into Quick Sync | `bridge/qsv_capture.py` (new), `hmd_bridge.py` `--video game`, `server.py` Desktop planet | Bridge: ffmpeg **16.0% → 1.4%** of the laptop, 57.3 → 58.9 fps, first frame 0.69 → 0.32 s. Desktop: **7.0% → 0.7%**, 1920×1080 at 30 fps. | Low–med. Falls back to the old chain when no frame arrives; `--no-zero-copy` on the bridge. A colour-range flag fix is included. |
| 3 | **Transcode decodes on the GPU** (`qsv_hw`: QSV decode + `vpp_qsv` + `h264_qsv`) | `gallery.py` `tx_command`, `server.py` `/tx` | 1080p 8-bit HEVC: CPU **10.4 s → 2.7 s**, same frames, seeking OK | Med. 10-bit HEVC fails on the GPU path; the loop falls back qsv_hw → qsv → x264 (about 0.5 s once per video). |
| 4a | Removed `Network.enable` (nothing used its events) | `server.py` `_open` | YouTube home page load: 366 network events in 6 s no longer reach Python. Cookies and UA override still work. Brave memory effect not yet measured. | Low. Tested in an isolated Brave. |
| 4b | Screencast paused while the phone shows Home, Theater menu or Gallery | `server.py` `want_cast`, `"ui"` handler | Brave stops encoding JPEGs nobody sees. The phone keeps the last frame. | Low. The page was already paused in those states. |
| 5 | perf.log records `srv_cpu`, `ff_cpu`, `kids` (helpers by name) and `other` (other programs), plus a console summary | `server.py` `_perf_others` | About 50 ms per 5 s sample; correctly attributed a test ffmpeg (74%) | Low. Only our own process tree is sampled: psutil needs about 7 ms per process on Windows, so scanning all 380 took 2.5 s. |

### Round 1 test details [TEST]

**Zero-copy capture (item 2):**
- 1600×720 Godot window, ffmpeg's own CPU per 10 s: old 13.2 s, zero-copy 1.4 s, zero-copy + GPU resize 1.7 s.
- Working command shape:
  `-init_hw_device d3d11va=d3d:<intel> -init_hw_device qsv=qs@d3d -filter_hw_device d3d -filter_complex "gfxcapture=…,hwmap=derive_device=qsv,format=qsv[,vpp_qsv=…]" -c:v h264_qsv … -bsf:v h264_metadata=video_full_range_flag=0`
- **Gotcha:** `gfxcapture` only uses the given device inside `-filter_complex`. As `-f lavfi -i` it creates its own device and the QSV mapping fails ("MFX session -9" or "Invalid argument").
- **Gotcha:** the Intel adapter index is found by a 1-frame probe (here 1; 0 is the MX130).
- **Colour:** without the range fix the stream is flagged full range and blacks lift. Colour error against the source: old chain 0.7, zero-copy 15.5, zero-copy + fix 1.0.
- **Through the real bridge** with a fake phone (20 s): zero-copy 58.9 fps at 5.5 Mbit/s; old chain 57.3 fps at 1.8 Mbit/s. Both stay under the 8 Mbit/s cap. The higher bitrate is not yet explained (more detail kept?). Watch Wi-Fi.

**Video upload switch (item 1):** the page was served locally and opened in an isolated headless Brave, and `uploadTex` was called on a playing 1280×720 video, 10 uploads per case:

| Case | Mode chosen | Result |
|---|---|---|
| Chrome UA, auto | `sub` | correct |
| iPhone UA, auto | `full` | correct |
| `?vtex=full` (Chrome) | `full` | correct |
| `?vtex=sub` (iPhone UA) | `sub` | correct |

Every case gave identical pixels, no GL errors and no page exceptions. This is Chromium's engine, so the speed-up on Safari itself still has to be measured on the iPhone.

**Transcode (item 3):** `tx_command` output on a 20 s 1080p24 HEVC + AC3 file:

| Case | qsv_hw CPU | qsv CPU |
|---|---|---|
| t=0 | 2.67 s | 10.39 s |
| t=5 (seek) | 2.14 s | 8.41 s |

Both give 1920×1080 H.264 yuv420p with identical frame counts. 10-bit HEVC: qsv_hw "Could not create the texture", then qsv works (192 frames).

**Network.enable (item 4a):** isolated headless Brave, YouTube home page. With and without enable: UA override OK, page UA correct, 7 cookies. Events in 6 s: 366 Network with enable, 0 without.

## Round 1 phone results (iPhone 12 on Wi-Fi, 2026-11-22) [LOG]

Two sessions (07:42–07:51 and 18:42–18:55), 269 samples, all `vtex=full`, 60 Hz. No `?vtex=sub` A/B run, no A08, Desktop or game stream yet.

| Mode | Before (iPhone, Wi-Fi) | Before (iPhone, hotspot) | **After Round 1** |
|---|---|---|---|
| vr (video) | 46.0 fps, JS 6.9 ms | 15.6 fps, JS 28.8 ms | **58.6 fps, JS 1.8 ms**, p95 19 ms |
| browser | 56.8 fps | 57.9 fps | **59.6 fps**, JS 0.6 ms |
| screen | 54.5 fps | – | **59.3 fps**, JS 0.7 ms |
| Laptop CPU (median) | 33–50% | 43–72% | **8–11%** (Brave about 1%, other programs about 6%) |

- **No slide over time.** VR video held 56–59 fps (median per minute) across the 13-minute session. 1080p video (17 samples) and 480p video both ran near 60. The old hotspot session slid to 10 fps. This session was on Wi-Fi, so heat may also differ, but against the earlier Wi-Fi sessions JS per frame is about 4× lower (6.9 → 1.8 ms).
- **Spikes:** JS max 180–570 ms appears only in the first ~30 s of a session or right after starting a video (loading). It doesn't recur.
- **Brave memory:** 740 → 931 MB over 9 minutes in the morning; 1146 → 628 MB in the evening. No runaway growth seen (previously 1.0 → 2.4 GB in 25 minutes). Needs a longer session to confirm.
- **New finding:** a steady **ffmpeg at 14–15% of the laptop** for about 10 minutes while a 720×480 DVD-rip MKV played (H.264 + AC3, plan `copy`: picture repacked, sound converted to AAC). That command uses 13.8% of the laptop **flat out** (26 MB in 6 s), so it ran unthrottled the whole time. It should mostly wait, because the phone stops reading 60 s ahead.
  - Pre-existing, not from Round 1. **Fixed 2026-11-22**, see below.

### Fix: conversion running flat out (2026-11-22) [TEST]

**Repro.** A headless Brave ran the page's real streaming code (`startTx` / `txFetch`) against a local server running the real `tx_command`, on a 4-minute 720×480 H.264 + AC3 MKV (plan `copy`):
- **Cause found:** the phone's 60-second read-ahead limit doesn't slow the laptop down. The browser buffers the HTTP response itself, so one unpaced request converted and sent the **whole rest of the file** (51 MB in 10 s) while the page had used about 14 MB.
- **On the iPhone:** a 16-minute rip is about 230 MB per pass. Each restart (after Safari evicts buffered data, a stall or a jump) converts the whole rest of the file flat out, which fits about 15% CPU for 10 minutes.
- **Ruled out:** the guess that full-buffer handling itself loops the fetch. With the buffer forced full there was still only one request.

**Fix 1, laptop** (`gallery.tx_command`): `-readrate 2 -readrate_initial_burst 20`. Each conversion now sends 20 s of video at once, then runs at 2× playback speed.
- Repro: a steady ~0.45 MB/s, playback never stalled, the buffer kept growing ahead.
- Measured: 9.4 MB and 1.64 s CPU in 12 s, against 38.5 MB and 5.67 s unpaced (the unpaced run finished the file in about 3 s).
- Applies to every conversion plan (`copy`, `qsv_hw`, `qsv`, `x264`).

**Fix 2, phone** (`index.html` `txAppend` / `txRetry`): while the buffer is full, every failed append and every chunk read started its own 500 ms retry chain, so chains piled up. The repro measured about 130 failed appends per second; it's now one retry timer, about 2 per second. Trimming old data on a full buffer now only happens when at least 10 s can be freed.

**Visibility:**
- The server console prints `converting from X s (plan, encoder), request N for this video` for each `/tx` request.
- perf.log carries `txf` (conversion requests for the current video) and `txq` (full-buffer errors) while a converted video plays.

**Next iPhone session:** if `txf` climbs during plain playback, Safari is evicting data and the page restarts. Pacing keeps the laptop cost low either way, but the restarts could then be avoided too.

## A08 picture quality (2026-11-22)

The owner reported the A08 looking much worse than the iPhone. Checked in perf.log:
- **Not a regression in what it renders.** Every A08 session since the start rendered 1599×720 at render scale 1.0. Videos came in at full resolution (1080p, 1440p, 4K earlier; the 480p was a DVD rip). The A08 never used the Round 1 upload change (`vtex=sub`).
- **The big gap is the hardware.** iPhone 12: 2532×1170, about 1266×1170 per eye. A08: 1600×720, 800×720 per eye. That is about 2.6× the pixels per eye, on a sharper screen.
- **Found and fixed: a 1-pixel canvas mismatch.** The A08 canvas was **1599** pixels wide on a 1600-pixel screen (CSS width × devicePixelRatio rounded down). The browser then stretches the whole frame by 1 pixel, which resamples every pixel with a slight blur. The iPhone's canvas matched its screen exactly (2532).
  - Round 2 sizes the canvas from Chrome's exact device-pixel size (`devicePixelContentBoxSize`), but only when it is within 2 px of the computed size. Under device emulation Chrome reported the CSS size there, which would have quartered the resolution; the guard was caught by the regression test.
  - To check on the A08: perf.log `w` should read **1600**.

## Round 2 (done 2026-11-22): phone page tidy-up

| Change | Where | Check [TEST, headless Brave, software WebGL, 1600×720, old vs new page] |
|---|---|---|
| Shader: 360 maths, cursor-ring maths and sharpening derivatives only computed in the branch that uses them | `FS` | 360 equirect and EAC pixel-identical; panel off by at most 1 level |
| Magnified textures: one sample instead of the 4-sample box (sharper and cheaper up close); minified unchanged | `FS` `uSharp` | flat 1080p chart: mean diff 0.15, max 10 levels (only where magnified) |
| Grass seating: one mesh instead of 70 draw calls per eye (same tufts, same order) | `drawSeats` | Theater Grass: mean diff 0.01, max 1 |
| Orbit theme rings: one mesh instead of 72 draw calls per eye, turned by the model matrix | `drawEye` | Home Orbit: sub-pixel edge shifts on the tiny rings only |
| Stars skipped when the Theater room fully encloses the view | `drawEye` | – |
| Canvas sizing via ResizeObserver: no layout read every frame; exact device pixels (fixes A08 1599 → 1600) | `resize` | sizes identical to before under emulation (1600×720) |

**Speed gain not yet measured.** A software-WebGL benchmark on the laptop was tried as a proxy, but a hidden headless tab doesn't drive `requestAnimationFrame` reliably, so it gave no usable numbers. Measure on the phones instead:
- **A08:** `w` = 1600, fps stays 90; watch battery drain over a session.
- **iPhone:** fps and JS per frame in the Theater room and the Home Orbit theme.
- **Both:** the `p95` frame time.

## Round 2 (original proposal)

| Change | Where | Expected gain | Risk |
|---|---|---|---|
| Move the 360/sphere maths (`normalize`, `atan`, `acos`, derivatives, `fwidth`) into the projection branches | shader, `index.html` ~284–294 | 30–50% less fragment work on both phones [EST] | Low–med (check the 360 seam) |
| Single texture tap for magnified video; keep the 4-tap sampler for panel text | ~298–300, ~4219 | Less bandwidth | Low |
| Bake Grass seating (70 draws per eye) and Orbit rings (72 per eye) into single meshes | ~3981, ~4287 | About 280 fewer draw calls per frame | Low |
| Skip the stars when the Theater room fully covers them | ~4238 | Small | Low |
| Reuse scratch matrices instead of new `Float32Array`s per draw | ~548–590, ~3313 | Fewer GC hitches | Low |
| Cache the canvas size; stop reading `clientWidth` every frame | ~3307, ~4365 | Fewer p95 spikes | Low |
| Player-bar time label: small separate texture instead of re-uploading 2048×320 every second | ~2577, ~2623 | One spike per second fewer | Low |
| Blending off for opaque draws | ~353 | Small | Low |
| iPhone: try `?dpr=2.4` (2532×1170 with MSAA now) | ~212, ~3305 | 20–40% less GPU bandwidth [EST] | Low |

## Round 3 (proposed): medium risk or the owner's call

- **Brave on the Intel GPU:** set `brave.exe` to Power saving in Windows Graphics settings. The MX130 can't decode VP9 or HEVC in hardware; the UHD 620 can. Reversible. [EST: screen-mode Brave CPU about ⅓]
- **Screencast acks:** frames dropped by the 30 fps pump are acked at once, so Brave can encode 60 JPEGs/s. Defer those acks.
- **Delay the YouTube prefetch** about 3 s after navigation (one `yt-dlp -J` lookup = 3.6 CPU-seconds), and start helpers (yt-dlp, thumbnails, CPU transcode) at below-normal priority. Add `-skip_frame nokey` to video thumbnails.
- **Game stream recovery:** the phone drops everything until the next keyframe (up to 1 s freeze). Intra-refresh encoding would recover gradually. (`hmd.html`)
- **Exact timewarp:** the timewarp assumes 90 ms. Direct push could carry each frame's pose timestamp.
- **Sharper still pages:** one high-quality `Page.captureScreenshot` about 300 ms after the page stops changing.
- **Theater tint:** read the 1×1 top mip through a pixel-pack buffer instead of `getImageData` once a second.
- **Parked by the owner** (game visual fixes on hold): lens pre-warp in the VR page; MSAA in the Godot eye views.

## Bugs and leaks found (not yet fixed unless noted)

- Desktop fallback closed the `VideoFrame` before `createImageBitmap` finished. **Fixed in Round 1.**
- tx MediaSource object URL never revoked (`index.html` ~1592).
- Phone video thumbnails clear `src` without `load()` (`index.html` ~3806). iOS limits live decoders.
- Turning Desktop off and on quickly can open two sockets (`index.html` ~1030).
- `theater.thumbs` grows without limit (small).
- `self.adopted` and `self.frame_tab` sets only grow (`server.py`).
- ffmpeg processes killed without `wait()` (transcode, desktop).
- `/gallery/thumb` and `/theater/thumb` read files on the event loop.

## How to check Round 1 on the phones

1. **iPhone:** VR video on Wi-Fi, not charging, Low Power Mode off, 10 minutes. Then the same with `?vtex=sub`. Compare `js` and `fps` per `vtex` in perf.log.
2. **A08:** a normal session. Expect no change on the phone side; laptop `ff_cpu` lower in Desktop mode.
3. **Desktop planet and game stream:** check the colours look right (no grey blacks). If anything is wrong, run the bridge with `--no-zero-copy`. The Desktop planet falls back by itself only if no frames arrive.
4. **Brave memory:** watch `brave_mb` over a 25-minute session (it was 1.0 → 2.4 GB).
5. **Where laptop CPU goes:** read `srv_cpu`, `ff_cpu`, `kids` and `other` in perf.log.

## Screen mode as H.264: feasibility (2026-12-05) [TEST]

"Screen mode" streams the Brave page to the phone as a CDP JPEG screencast. Phone logs: iPhone JPEG decode 22 ms/frame on Wi-Fi, about 75 ms when hot (13 fps on 2026-11-22); Brave 40–45% of the laptop encoding JPEGs during a site video.

**Test:** an isolated Brave (temp profile, the server's flags, window parked at x=-4000, 1400×900, zoom 1.25) playing a 60 fps test video, 10 s each:

| | CDP JPEG screencast (today) | Window capture → zero-copy → h264_qsv |
|---|---|---|
| Frames | 59.6 fps, ~40 KB JPEG each | 58 fps (580 in 10 s), H.264 |
| Brave CPU | 17.5% of the laptop | 5.6% |
| ffmpeg CPU | – | 2.5% |
| Phone decode | JPEG on the main thread | hardware H.264 (WebCodecs, as Desktop/Games) |

**Findings for building it:**
- `gfxcapture` captures the **off-screen** Brave window with real content (it doesn't need to be on screen; it must not be minimised, which the server already ensures).
- **Crop to the page:** the window includes tabs, the address bar and info bars. Use the rectangle of the `Chrome_RenderWidgetHostHWND` child window relative to the top window's client area. `innerHeight`/`outerHeight` from the page are unreliable off-screen (gave 2 px).
- **Measure DPI-aware** (`SetThreadDpiAwarenessContext(-4)`): at 125% scaling, unaware calls return scaled sizes (crop 137 instead of 171) and leave a strip of the info bar.
- The page area is 1750×931 real pixels here, so H.264 can also go **above** the screencast's 1280×720 cap.
- Keep the page's aspect ratio (scale with `vpp_qsv` to a width, height to match).
- Open: tab switches, Tor windows, pop-ups and resizes must update the hwnd and crop; CDP input stays as it is.

## Single-GPU and other-vendor machines (2026-12-05)

What happens on a machine without this laptop's Intel + NVIDIA pair:

| Machine | Rendering (Godot / Brave) | Window capture | H.264 encode |
|---|---|---|---|
| **Intel only** (most laptops) | Fine | Fine; zero-copy works (adapter probe finds index 0) | Quick Sync: fine |
| **NVIDIA only**, or Intel iGPU disabled (common on desktops) | Fine | Fine (`gfxcapture` is vendor-neutral) | **No Quick Sync.** Zero-copy is skipped automatically; then see below |
| **AMD only** | Fine | Fine | **No Quick Sync**, same as above |

- **VR browser server:** Desktop/Games try `qsv_zc → qsv → x264`, transcodes try `qsv_hw → qsv → x264`. They work everywhere, but non-Intel machines end up on **CPU x264**, which is heavy at 1080p.
- **Bridge (`hmd_bridge.py`):** **no automatic fallback.** With `--encoder qsv` (the default) and no Quick Sync, ffmpeg fails, the bridge never switches to x264, and the phone keeps reconnecting with no picture. `--encoder x264` has to be passed by hand.
- **ffmpeg 9.0.2 here also has `h264_nvenc`, `h264_amf` and `h264_mf`** (Media Foundation, any vendor). NVENC/AMF can't load on this laptop. `h264_mf` encodes in its default mode; its forced-hardware low-latency mode gave 0 frames in a first try (input format to check).
- `tools/nvidia_vulkan_icd.ps1` / `start_hmd_nvidia.bat` are harmless elsewhere: no NVIDIA means no extra Vulkan driver, and `--gpu-index 0` is the only GPU.

**Encoder auto-detect (built 2026-12-05) [TEST]:** `bridge/encoders.py`, used by the bridge and the VR browser server.
- **Order:** Quick Sync → NVIDIA NVENC → AMD AMF → Windows Media Foundation → CPU x264. Each one encodes 5 test frames once per run (2.6 s here); only those that succeed are used. On this laptop: Quick Sync, Media Foundation, x264.
- **Untested:** the NVENC and AMF settings come from the ffmpeg docs; this laptop can't run either. If their options were wrong, the probe would drop them.
- **Bridge:** `--encoder auto` (new default). Tries each working encoder, Quick Sync zero-copy first for `--video game`. An encoder that gives no keyframe is skipped for the rest of the run. `--encoder qsv|nvenc|amf|mf|x264` forces one. The start-up line prints what was found.
- **Server:** Desktop/Games try `qsv_zc → qsv → mf → x264` here (`mf → x264` without Quick Sync). Conversions try `qsv_hw → qsv → nvenc/amf → x264`, **never Media Foundation**: in fragmented MP4 its H.264 comes out unreadable ("No start code", even with `+global_header`), while in FLV (live streams) it is fine. The probe runs in the background at server start.
- **`CRP_ENCODERS=mf,x264`** (environment variable) limits the list, to mimic a machine without Quick Sync.

| Bridge, `--video game`, fake phone | Encoder used | Delivered | ffmpeg CPU |
|---|---|---|---|
| This laptop, auto | Quick Sync zero-copy | 57 fps (up to 59.8 steady) | 1.7% |
| `CRP_ENCODERS=mf,x264` (no Quick Sync) | Media Foundation | 43 fps (40–46) | 12.1% |
| `CRP_ENCODERS=x264` (no hardware) | x264 | 47 fps (45–50) | 17.1% |
| Probe "finds" NVENC but it fails on the stream | NVENC → x264 automatically | first picture 1.4 s; next connection skips NVENC (0.6 s) | – |

Media Foundation on the CPU-copy path runs slower than Quick Sync zero-copy (40–46 fps vs 55–60) and uses more CPU, but still less than x264 here. On machines with NVIDIA or AMD, NVENC/AMF are tried first.

## Screen mode as H.264: built (S1, 2026-12-05) [TEST]

**How it works:**
- The phone opens `/ws/screen` when the server puts it in screen mode (not for Desktop/Games, which already stream H.264).
- The server finds the tab's Brave window: all windows are parked at the same spot, so it nudges this one down with `Browser.setWindowBounds`, sees which window moved, and parks it again. Then it measures the page area (DPI-aware `Chrome_RenderWidgetHostHWND` rect) and runs `gfxcapture` cropped to the page → encoder chain (Quick Sync zero-copy first; see encoder auto-detect) → H.264 at 60 fps.
- It re-checks every 2 s; another tab or a moved page area (an info bar) restarts the capture.
- The JPEG screencast pauses while H.264 keyframes/frames flow and resumes when the stream stops.
- **Phone:** a second WebCodecs decoder writes into the browser panel's own texture, so pointer, zoom and the cinema screen are unchanged. JPEG frames are ignored while H.264 is live.

**Fallbacks:**
- The server can't capture (Tor real full screen, `--headless`, no window found, no encoder): it sends `{"error"}` and the JPEG picture stays.
- **Watchdog:** keyframes arrive but nothing decodes within 3 s, or the decoder errors. The phone closes the stream for that video, and the server resumes JPEG.
- `?screen=jpeg` keeps the old JPEG picture.

**Results** (real server on a test port, throwaway Brave profile, a page playing a 60 fps canvas video as a `MediaStream`, so the server falls back to screen mode as with an unresolvable site video; scripted phone):

| Run | JPEG screen mode (today) | H.264 screen mode | First keyframe | After closing `/ws/screen` |
|---|---|---|---|---|
| 1 | 25.1 fps, Brave 29.1% | **58.6 fps**, Brave **11.3%**, ffmpeg 1.5%, JPEG 0/s | 2.1 s | JPEG back at 26.8 fps |
| 2 | 25.2 fps, Brave 28.4% | 51.0 fps, Brave 7.3%, ffmpeg 1.2% | 1.8 s | 25.8 fps |
| 3 | 26.6 fps, Brave 25.0% | 59.6 fps, Brave 10.7%, ffmpeg 1.6% | 1.6 s | 25.5 fps |
| 4 (after the re-pause fix) | 25.5 fps, Brave 23.0% | 52.1 fps, Brave 9.6%, ffmpeg 1.5% | 2.3 s | 25.8 fps |

- A decoded frame showed only the page (no tabs, address or info bar; one grey pixel row at the bottom from rounding, 721 vs 720).
- **Phone page** (real `index.html` in headless Brave against a stub replaying the recorded stream): frames decode into the panel texture (1280×722). A stream with broken frames: "Decoder error", the page gave up at once and closed the stream.
- **Real phones (2026-12-05) [LOG]:**

| Phone, browser screen mode | JPEG (before) | H.264 (S1) |
|---|---|---|
| Galaxy A08 | 90 fps, 16 page frames/s, 13 ms JPEG decode, Brave 21% | **90 fps**, 17–30 page frames/s (5–8/s for 15 s: video loading or paused?), Brave **7–11%**, ffmpeg ~1% |
| iPhone 12 (Safari decodes it) | 53.6 fps on Wi-Fi (13 fps hot), 22–75 ms decode, p95 31 ms, Brave 40–45% | **59.8 fps**, 20–44 page frames/s, p95 **17 ms**, Brave **2.7–11.6%**, ffmpeg ~1% |

  - The switch from JPEG to H.264 took about one 5 s sample on both phones; the watchdog never fired.
  - The iPhone also ran the Desktop planet through zero-copy capture: 59.8 fps, ffmpeg 0.3–0.9%.
- **Still untested:** Tor windows, and tab switches during screen mode.
- **Note:** window capture only sends frames when the page changes. A paused video sends none, and the phone keeps the last picture. If the JPEG screencast gets restarted during such a pause, the stream pauses it again as soon as H.264 frames flow.
