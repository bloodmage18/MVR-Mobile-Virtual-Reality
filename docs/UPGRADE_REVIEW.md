# Upgrade review: libraries, techniques and similar projects

**Date:** 2026-12-05 · **For:** deciding which upgrades to pull in, piece by piece · **Related:** [ROADMAP.md](ROADMAP.md), [PERF_REVIEW.md](PERF_REVIEW.md)

Four research passes (streaming, video, phone rendering, multiplayer/desktop/similar projects), then each suggestion checked against our code. Sources are linked per item. "Unverified" means the research found no primary source.

**Free-only rule (2026-12-05).** MVR is free: no payments or subscriptions in it, and nothing we build on may cost money. If something truly has to be bought, it must be a one-time development purchase that stays usable for good. Paid or subscription items below are marked **Paid: no** with the free replacement.

**Cost key.** Effort: **S** = part of one small round, **M** = 1 to 3 rounds, **L** = a big project. Money is free unless stated.
**Call:** **Now** = worth doing soon, **Later** = when the related feature starts or a problem shows up, **Skip** = not worth it for us.

## Risks found

| Risk | Status | Fix | Cost |
|---|---|---|---|
| yt-dlp needs a JavaScript runtime for YouTube (Deno by default) | **Covered.** We pass `--js-runtimes node` and Node 24 is installed | none | – |
| yt-dlp and `yt-dlp-ejs` must be the same matching pair. A plain `pip install -U yt-dlp` can break YouTube | We never update yt-dlp at all (2026.10.26 now). YouTube changes break old versions every few weeks | Update on start or weekly with `pip install -U "yt-dlp[default]"`, show the version in the UI | S · Now |
| YouTube PO tokens / SABR formats (wiki updated Jul 2026) | Not hit yet | Log which YouTube client served each video. If 403s or missing qualities appear: the bgutil PO-token plugin (uses Node) | M · Later |

## Already done (the research suggested these; our code has them)

- Low-latency Quick Sync for the Desktop and game stream: `-bf 0`, `-async_depth 1`, `veryfast`.
- `optimizeForLatency` on the phone's video decoder.
- `ManagedMediaSource` for the iPhone (iOS 17+).
- MKV/AC3 files with an H.264 picture are only repacked (picture copied, sound converted), not re-encoded.
- HEVC decoded on the Intel GPU (`qsv_hw`, about 6x less CPU).
- Display format guessed from names (SBS, TB, 180, 360 words).
- Pacing the conversion (`-readrate`).

## 1. Streaming (browser picture, Desktop, games, sound)

| # | Upgrade | Now | Benefit | Cost | Call |
|---|---|---|---|---|---|
| S1 | **Browser picture as H.264 video** through our existing window-capture to Quick Sync to WebCodecs path, instead of the browser's own JPEG frames | **Half done (0f81e14):** a site's full screen (screen mode) already streams Brave's window as H.264: 51–60 fps vs 25, Brave 7–11% vs 23–29%. The normal browser panel still sends JPEG frames | Hardware encoding, much less Wi-Fi data at the same sharpness, smoother scrolling (30 to 60 fps). One picture path on the phone | M · risk: the hidden Brave window must keep drawing while off-screen (we already run it windowed off-screen for Tor; needs a test) | **Now** (biggest single win) |
| S2 | Quick Sync extras: intra refresh (`-int_ref_type`), `-low_delay_brc 1` | Periodic keyframes | No keyframe bursts on Wi-Fi (fewer hiccups), steadier frame sizes | S · check the UHD 620 driver accepts them | Now |
| S3 | `hardwareAcceleration: "prefer-hardware"` and dropping stale frames on the phone | Decoder queue not capped | Lower delay after a Wi-Fi hiccup | S | Now |
| S4 | Browser sound as **Opus via WebCodecs** with a drift-controlled jitter buffer, and shared timestamps for picture/sound sync | PCM/Opus mix | About 10 to 20x less data than PCM. Stops slow delay build-up. iPhone needs iOS 26 for AudioDecoder (keep PCM fallback) | S–M | Now (with sound sync, which was skipped earlier) |
| S5 | HEVC option for the Desktop/game stream | H.264 | About 30–40% less data at the same quality | S–M · A08 support unknown until probed | Later |
| S6 | WebRTC (UDP) instead of WebSocket | WebSocket (TCP) | Recovers better on bad Wi-Fi. About 50 ms reported | M–L · needs software x264 or a WHIP server | Later, only if Wi-Fi stalls are measured |
| S7 | Windows capture `MinUpdateInterval` / dirty regions | Fixed rate | Less GPU and power on still pages | S–M · barely documented | Later |
| S8 | CEF (embedded Chromium, free BSD licence) shared-texture rendering, as a **second browser engine you toggle in the desktop app** (e.g. for private browsing, where losing sign-ins does not matter) | Brave | True zero-copy, frames only when the page changes | L · no Brave sign-ins, extensions or DRM video (Netflix-style sites) in that engine; Intel shared-texture support unverified | Later (desktop app option, after S1 shows whether it is still needed) |
| S9 | Neko / Selkies / Hyperbeam | – | – | Linux containers or a paid cloud service | Skip (read Selkies' design notes for ideas) |
| S10 | Python process-loopback libraries | Our C# capture | One language fewer | – | Skip (ours works) |

Sources: [WGC](https://learn.microsoft.com/en-us/uwp/api/windows.graphics.capture.graphicscapturesession) · [CDP Page](https://chromium.googlesource.com/devtools/devtools-frontend/+/HEAD/node_modules/devtools-protocol/pdl/domains/Page.pdl) · [qsvenc options](https://ffmpeg.org/doxygen/7.1/qsvenc_8h_source.html) · [VideoDecoder](https://developer.mozilla.org/docs/Web/API/VideoDecoder/isConfigSupported_static) · [AudioDecoder support](https://caniuse.com/mdn-api_audiodecoder) · [Chrome HEVC WebCodecs](https://groups.google.com/a/chromium.org/g/blink-dev/c/3h8lL8a377c) · [ffmpeg WHIP](https://ffmpeg.org/pipermail/ffmpeg-devel/2025-June/344597.html) · [Selkies](https://github.com/selkies-project/selkies)

## 2. Video (player, conversion, subtitles, formats, sync)

| # | Upgrade | Now | Benefit | Cost | Call |
|---|---|---|---|---|---|
| V1 | **yt-dlp auto-update** (`[default]` form) + version in the UI | Never updated | YouTube keeps working | S | **Now** |
| V2 | DeoVR/HereSphere filename tags: `_LR`, `_RL`, `_3DH`, `_3DV`, `_OverUnder`, `_MKX200`, `_fisheye` ... (a filename tag wins over other detection) | Common words only | Downloaded VR files open in the right format | S (fisheye display needs a new shader: M) | Now (tags), Later (fisheye) |
| V3 | Remember settings per video (format, swap eyes, zoom, subtitle size/depth) | Per session only | Files open the way you left them | S–M | Later (with profiles) |
| V4 | **HLS segments** for converted files (4 s pieces, restart at the piece you seek to, keep finished pieces on disk) like Jellyfin | One continuous stream | Instant seeking and resume, and watching again costs no conversion | M–L | Later (with hls.js, V5) |
| V5 | hls.js / shaka-player instead of parts of our own MSE code | Own MSE code | Adaptive quality, tested buffering. iPhone support via ManagedMediaSource | M · risk of breaking what works now; iPhone reports mixed | Later (with V4) |
| V6 | Proper ASS/SSA subtitles with **JASSUB** (libass in WebAssembly, MIT) drawn onto our subtitle quad | Styling stripped to plain text | Anime/fansub subtitles look right (positions, styles) | M · several MB download; heavy typesetting may load the A08 | Later (only for .ass files) |
| V7 | **Watch-together sync** (Syncplay + Jellyfin SyncPlay pattern): host laptop is the clock, NTP-style offset (lowest-delay of ~8 pings), "play at time T", playback-speed nudge 0.95–1.05x for small drift, seek above ~1–2 s, wait until everyone is ready | – | A proven design instead of inventing one | M (part of the feature) · test fractional speeds on the A08 | When watch-together starts |

Sources: [yt-dlp EJS](https://github.com/yt-dlp/yt-dlp/wiki/EJS) · [PO token guide](https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide) · [hls.js](https://github.com/video-dev/hls.js/) · [WebKit MMS bug](https://bugs.webkit.org/show_bug.cgi?id=266764) · [JASSUB](https://github.com/ThaUnknown/jassub) · [HereSphere tags](https://heresphere.itch.io/heresphere-vr-video-player-quest-2/devlog/397826/update-v07-released) · [Syncplay constants](https://raw.githubusercontent.com/Syncplay/syncplay/master/syncplay/constants.py) · [Jellyfin SyncPlay notes](https://openwatchparty.com/technical/jellyfin-syncplay-reference)

## 3. Phone rendering, tracking and heat

| # | Upgrade | Now | Benefit | Cost | Call |
|---|---|---|---|---|---|
| R1 | **Frame-rate cap** (60, or the A08's display rate) plus a **30 fps "cool" mode**, draw only when something changed, **lower resolution automatically** when frames get slow | Draws every frame as fast as possible, no cap | The main lever on phone heat and battery. The browser gives no heat signal on phones, so frame time is our signal | S–M | **Now** |
| R2 | **Godot web game heat and shadow settings**: max fps 60/30, lower render scale, MSAA and glow off; shadows: raise shadow bias and normal bias, shorten shadow distance, or baked/blob shadows on phones | Defaults | Should cut the iPhone game heat. Likely fixes the broken shadows (cause unverified: shadow depth precision on iPhone WebGL) | S | **Now** (cheap test) |
| R3 | **Head-motion prediction** (~30–50 ms ahead from the gyro) with a Mahony-style correction | Own filter, no prediction | Less felt lag, less nausea | S–M (prediction can be tuned down) | Now |
| R4 | **Lens distortion correction** with a precomputed mesh (Cardboard SDK style, k1/k2) | No distortion correction at all (lens card = eye separation + field of view) | Straight lines stay straight, sharper edges; mesh is cheaper than per-pixel maths. No colour-fringe correction (too costly on the A08) | S–M | Now (try it; you judge the look) |
| R5 | Read a **Cardboard viewer QR code** into the lens card (camera scan on Android, or paste the link) | Lens set by hand | One-step setup for any bought headset | S–M · old goo.gl links may not resolve | Later |
| R6 | Android "relative orientation" sensor (no compass jumps) | deviceorientation | Cleaner tracking on Android | S (Android only, fallback stays) | Later |
| R7 | WebXR stand-in in the game frame so web VR games (three.js, A-Frame, Godot WebXR) run in our page | – | Ready-made web VR games playable | M–L | Later (roadmap item) |
| R8 | WebGPU / multiview / foveation | WebGL2 | Uncertain on our phones | L / not on iPhone | Skip (multiview: later, A08 only) |
| R9 | **Godot native app on Godot's built-in MobileVRInterface** (Cardboard-style stereo, lens k1/k2 from our lens card) | – | No plugin needed for the test app | M | Now (for the Godot test app) |
| R10 | Godot H.264 video: our own Android MediaCodec plugin (the only cool-running path); ffmpeg extensions are software decode (hot) and bring licence questions | – | Video in the native app | M–L | Later (keep video in the web page meanwhile) |

Sources: [Cardboard proto](https://github.com/googlevr/cardboard/blob/master/proto/cardboard_device.proto) · [Cardboard distortion](https://developers.google.com/cardboard/reference/c/group/lens-distortion) · [Cardboard head tracker](https://developers.google.com/cardboard/reference/c/group/head-tracker) · [Sensor prediction](https://smus.com/sensor-fusion-prediction-webvr) · [Compute Pressure](https://developer.chrome.com/docs/web-platform/compute-pressure) · [WebGPU status](https://github.com/gpuweb/gpuweb/wiki/Implementation-Status) · [MobileVRInterface](https://docs.godotengine.org/en/stable/classes/class_mobilevrinterface.html) · [EIRTeam.FFmpeg](https://github.com/EIRTeam/EIRTeam.FFmpeg) · [GAST](https://github.com/jamesso/gast) · [Godot iOS WebGL issues](https://forum.godotengine.org/t/webgl-context-loss-and-app-crash-in-godot-4-3-exported-web-on-ios-browsers/81024)

## 4. Multiplayer, pairing, parental controls, desktop app

| # | Upgrade | Benefit | Cost | Call |
|---|---|---|---|---|
| M1 | **Radmin for tests only**: private network with a password, peer port bound to the Radmin address only, a key per peer, no phone/admin pages on it | Safe testing (public Radmin networks put strangers on your LAN) | S | **Now** (with the peer link) |
| M2 | Peer protocol as plain JSON over WebSocket so the transport can be swapped later | Radmin today, anything later | S | Now |
| M3 | Tailscale for people without Radmin (Android/iOS apps too, good NAT traversal) | Works for anyone | S–M · free Personal plan (6 users, non-commercial; MVR is free so it fits). Headscale/NetBird self-hosting needs a server: **Paid: no** | Later (optional, free plan only) |
| M4 | WebRTC data channels (aiortc) with free public STUN | No VPN for most friends | M–L · the ~15–25% of connections that need a TURN relay server: **Paid: no**; those users fall back to Radmin or Tailscale (free) | Later |
| M5 | ZeroTier / libp2p | – | ZeroTier free tier cut to ~10 devices; Python libp2p immature | Skip |
| M6 | **QR + PIN phone pairing** (Sunshine/KDE Connect pattern): QR with address + one-time code + certificate fingerprint; phone gets its own device key; revoke from admin | Replaces the shared key; the base of profiles | S–M | **Now** (profiles step) |
| M7 | **Find the laptop automatically** (mDNS, like ALVR) and a **guided certificate install page** with steps for Android and iPhone | Easier first setup | S | Now |
| M8 | Real certificate for the LAN (own domain + Let's Encrypt, like Plex) | No certificate install on phones | L · yearly domain and a DNS service: **Paid: no**. Keep our own free certificate authority + the guided install page (M7). The Godot phone app (roadmap 6) removes the certificate step anyway | Skip |
| M9 | **Per-profile site blocking through the browser control channel** (CDP Fetch on every tab and popup) + SafeSearch / YouTube Restricted per profile | Restrictions per profile, no system changes | M · must catch every new tab or a gap opens | Now (restrictions step) |
| M10 | Chromium policies for Brave (registry) | Strong blocking | S · affects your own everyday Brave too | Optional "strict laptop" mode only |
| M11 | Family DNS: CleanBrowsing Family or AdGuard Family public resolvers (free, no account) | Cheap catch-all | S · NextDNS stops filtering after its free 300k queries/month: not used | Later |
| M12 | **Tray icon (pystray) + our admin web page** (pywebview optional) | Simple desktop app, same Python | S | Now (desktop app step) |
| M13 | **PyInstaller (folder mode) + Inno Setup installer**, LGPL ffmpeg build, yt-dlp updating itself (all free) | One-click install | M · antivirus false alarms: folder mode + Microsoft's free false-positive submission. Paid code signing: **Paid: no**; free option to check: SignPath's free signing for open-source projects (unverified for us) | Later |
| M14 | SteamVR games on the phone: PhoneVR (free) is stuck on an old ALVR version; VRidge is paid: **Paid: no**; the MX130 is far below SteamVR's minimum | – | – | Skip (revisit PhoneVR/ALVR if they catch up) |
| M15 | **iOS without the $99/year Apple account or a Mac**: build the Godot iOS app on GitHub Actions' free macOS machines (free for public repositories), install it from Windows with a free Apple ID (AltStore/Sideloadly; re-sign every 7 days, max 3 apps) | iPhone app at no cost | M · unverified for Godot exports; the 7-day re-sign is a nuisance. Worst case: a used Mac as a one-time purchase | Later (when the Godot app reaches iOS) |

Sources: [Radmin review](https://www.security.org/vpn/radminvpn/) · [Tailscale pricing](https://tailscale.com/pricing) · [ZeroTier pricing](https://www.zerotier.com/pricing) · [aiortc](https://pypi.org/project/aiortc/) · [Wolf/Moonlight pairing](https://games-on-whales.github.io/wolf/stable/protocols/http-pairing.html) · [Sunshine clients](https://github.com/LizardByte/Sunshine/pull/2042) · [CDP Fetch](https://chromedevtools.github.io/devtools-protocol/tot/Fetch/) · [Brave policies](https://support.brave.app/hc/en-us/articles/360039248271) · [NextDNS limit](https://help.nextdns.io/t/p8hmvaw/what-happens-after-300k-queries) · [FFmpeg legal](https://www.ffmpeg.org/legal.html) · [ALVR](https://github.com/alvr-org/ALVR/wiki/Information-and-Recommendations) · [PhoneVR](https://github.com/alvr-org/PhoneVR) · [VRidge](https://store.steampowered.com/app/2677750/VRidge)

## Suggested bundles

| Bundle | Items | Effort | When |
|---|---|---|---|
| **A. Quick wins** (before profiles) | V1 yt-dlp update, R1 fps cap + cool mode + auto resolution, R2 Godot game heat/shadow settings, S2+S3 stream tweaks, V2 filename tags | ~2 small rounds | After the restructure |
| **B. Picture quality** | S1 browser as H.264 video, R4 lens distortion mesh, R3 head prediction | 2–3 rounds | After A (each one phone-tested on its own) |
| **C. Sound** | S4 Opus + jitter buffer + sync (also covers the skipped sound-sync item) | 1–2 rounds | After B |
| **D. Profiles step** | M6 pairing, M7 discovery + certificate page, M9 per-profile blocking | part of step 2 | Roadmap step 2 |
| **E. Multiplayer step** | M1, M2, V7 | part of steps 3–4 | Roadmap steps 3–4 |
| **F. Later** | V3–V6, S5–S7, R5–R7, R10, M3, M4, M8, M11, M13 | – | When the related feature starts |

Under the free-only rule, nothing above needs money. The paid options (TURN relay, own domain, paid code signing, VRidge, the $99/year Apple account, Tailscale paid plans, NextDNS beyond its free limit) are dropped or replaced by free ones (M3, M4, M8, M11, M13, M14, M15). The only possible purchase is a one-time used Mac for iOS, if the free GitHub Actions route fails.
