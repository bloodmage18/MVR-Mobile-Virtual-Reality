# MVR: Mobile Virtual Reality

Turn a phone and a cheap Cardboard-style headset into a VR media and game station, powered by a Windows laptop.
Free, with no payments or subscriptions.

In the headset you get:

- **Home**: planets to pick from (hold Start to come back).
- **Browser**: a real Brave browser running hidden on the laptop, with your sign-ins. Videos on any page play in VR
  (flat on a curved screen, 3D side by side, 180, 360), with subtitles, a player bar and display formats.
- **Theater**: a cinema room with "Now showing" and continue watching.
- **Gallery**: photos and videos from laptop folders or the phone itself (MKV, HEVC, AC3 converted on the fly).
- **Desktop**: the laptop screen in the headset.
- **Games**: phone-run web games (the Godot school game, Sky Race) and laptop games streamed by their window (Sky Race's laptop build).

The phone shows a web page (WebGL2), so nothing is installed on it. An Xbox controller, plugged into the laptop
or the phone, drives everything.

## Quick start

1. **Install** Python 3.12+ and the packages: `python -m venv .venv`, then
   `.venv\Scripts\python -m pip install -r requirements.txt`. Install ffmpeg (`winget install ffmpeg`) and
   Brave.
2. **Sign in once** (optional): `launchers\sign_in.bat` opens the hidden browser's profile in a normal window.
   Sign in to YouTube and other sites, then close it.
3. **Start**: double-click `start.bat`. The **MVR desktop app** opens (and a tray icon, bottom right).
4. **Pair the phone** (same Wi-Fi): press **Pair a phone** in the app and scan the QR code with the phone (or
   open the address it shows and type the code). The first time, install and trust the laptop's certificate
   (`/ca.crt`, see [phone_games/README.md](phone_games/README.md), "Trust this laptop").
5. The phone opens its own address: save it. Tap the start screen, put the phone in the headset.

Each phone's address holds its own key: don't share it. The desktop app also has the remote control, phones,
profiles, library (Gallery folders, games, Continue Watching), settings and logs. Full instructions and controls:
[host/README.md](host/README.md).

## Folders

| Folder | What it is |
|---|---|
| `start.bat` | Starts MVR (the laptop server) |
| [`host/`](host/) | The laptop server (`server.py` and helpers: browser control, video finding, gallery, theater, games, subtitles) and the phone page (`web/index.html`) |
| [`phone_games/`](phone_games/) | The phone-side game bridge (`game_web/hmd_web.js`: head tracking + controller for web games), the controller relay, and the older phone-rendered test scene |
| [`games/school/`](games/school/) | The Godot 4.7 school horror game (built for the phone with `launchers\build_game.bat`) |
| [`games/sky_race/`](games/sky_race/) | Sky Race, an endless race through the sky against rival jets (Godot 4.7; a phone build and a laptop build, `launchers\build_sky_race.bat`) |
| [`streaming/`](streaming/) | The laptop-rendered path: stream a Godot game window to the phone over USB or Wi-Fi (`hmd_bridge.py`) |
| [`common/`](common/) | Shared by the servers: certificates (`certs.py`), video encoder detection (`encoders.py`), zero-copy capture (`qsv_capture.py`) |
| [`launchers/`](launchers/) | The other start scripts (sign-in, game build, streaming, phone test) |
| [`tools/`](tools/) | Helper scripts (sound generation, NVIDIA Vulkan fix) |
| [`docs/`](docs/) | [Roadmap](docs/ROADMAP.md), [upgrade review](docs/UPGRADE_REVIEW.md), [devices and tests](docs/DEVICES.md), [performance](docs/PERF_REVIEW.md), [GPU notes](docs/GPU_NVIDIA.md), design and older plans |
| [`legacy/`](legacy/) | Earlier attempts kept for reference: the Godot Home Space library, the native iOS app, notes and speech-to-text tools |
| `data/` | **Your local data**, never committed: the browser profile (sign-ins), caches, the certificate and access keys, the game build, your own lists (`gallery.json`, `games.json`) |

## Status

Working: everything listed above, on a Galaxy A08 (Android, Chrome) and an iPhone 12 (Safari), with a laptop
with Intel Quick Sync. Profiles (a browser per person, PINs), phone pairing and the desktop app are done. What comes
next (multiplayer between laptops, watch-together, a Godot phone app) is in [docs/ROADMAP.md](docs/ROADMAP.md).
