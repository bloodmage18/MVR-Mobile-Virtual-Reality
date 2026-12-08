# MVR roadmap

What is decided, what is next and everything still to do. Update it when a step is done or a decision changes.

**Last updated:** 2026-12-05 · Upgrade options with costs: [UPGRADE_REVIEW.md](UPGRADE_REVIEW.md)

## Decisions (2026-12-05)

| Topic | Decision |
|---|---|
| **Cost** | **MVR is free**: no payments or subscriptions in the app, and nothing we use may cost money. A purchase only as a last resort, one-time, for development, usable for good. |
| Browser engine | Brave (with your sign-ins) stays the default. A second engine without sign-ins (CEF, zero-copy) may come later as a **toggle in the desktop app**, e.g. for private browsing. |
| Users per laptop | **One phone per laptop** for the first version. Two phones on one laptop come later by running two server copies (each with its own Brave and port). |
| Multiplayer | **Peer to peer between laptops**: phone ↔ its own laptop server ⇄ network ⇄ the friend's laptop server ↔ the friend's phone. Phones never join the VPN; the laptop is the bridge. |
| Test network | **Radmin VPN** (the user's group is already set up). The peer link must not depend on Radmin: it is one way to reach a peer, WebRTC (internet, no VPN) comes later. |
| Voice chat | Later, after watch-together works. |
| Phone app | A **Godot** app (Android first). iOS needs a Mac (none yet) and an Apple developer account. Start with a test app before any rewrite (video is the risk, see below). The web page keeps working until the Godot app catches up. |
| Desktop app | **Python** (the server is already Python): tray icon + admin page on the laptop only, then an installer. |

## Order of work

1. **Restructure and clean up the repository** (presentable layout, root README, one launcher). *Done 2026-12-05.*
2. **Profiles and identity** (standalone, one phone per laptop), then wrap up and check that everything still works on the phones. *Done (P1-P3).*
3. **Peer link** between two laptops over Radmin with a simple test scene (presence only).
4. **Watch-together** for online videos (YouTube, Bilibili), then local files, then voice.
5. **Desktop admin app** round 1 (profiles, folders, games, browser choice, sign-in button, Multiplayer tab). *Round 1 done.*
6. **Godot phone test app** (can run beside 3 to 5).
7. Multiplayer in our phone games; two server copies on one laptop; web VR (WebXR) games.

## 1. Restructure and clean-up

**Done 2026-12-05.** Old → new:

| Before | Now |
|---|---|
| (none) | `README.md`, `requirements.txt` at the root |
| `vr_browser_test.bat` | `start.bat` |
| `vr_browser_test/` | `host/` (`DESIGN_V2.md` → `docs/`, `login.bat` → `launchers/sign_in.bat`) |
| `phone_host/` | `phone_games/` (certificate helpers → `common/certs.py`, `build_game.bat` → `launchers/`) |
| `bridge/` | `streaming/` (`encoders.py`, `qsv_capture.py` → `common/`) |
| `godot_project/` | `games/school/` |
| `home_space/`, `on_hold_ios/` | `legacy/home_space/`, `legacy/ios/` |
| `stt*.py`, `stt_config.jsonc` / `dream.txt`, `papers to study`, `planb.md`, `research_report.md` | `legacy/stt/` / `legacy/notes/` |
| `PLAN_*.md` | `docs/plans/` |
| other root `.bat` files | `launchers/` (each switches to the repo root first; `phone_host_test.bat` → `phone_games_test.bat`) |
| local data in `vr_browser_test/` (profile, cache, lists, perf log), `phone_host/` (cert, game build), `bridge/` (sensor report) | `data/` (git-ignored), moved as is: same certificate, same access key, same Brave profile |

Checked after the move: the host server starts (certificate, key, Brave profile, controller found), the phone page shows the browser picture, the Games list finds the school game, a YouTube video plays in VR at 1080p and B returns; the phone_games test server and the streaming bridge start.

Later rounds: split `host/server.py` (~4 600 lines) and the phone page (~5 100 lines) into modules, one area per file.

## 2. Profiles and identity (standalone)

**P1 done 2026-12-05:** profiles on the laptop (`host/profiles.py`, `data/profiles.json`), "Who's watching?" in the
headset (remembered per phone with a token), optional 4-digit PINs (salted hash, 5 tries then a 1-minute lock),
add / edit / delete from the headset by admin profiles, player settings / Continue Watching / Gallery favourites
per profile, Home X = switch. Tested on the headless test phone; not yet on the real phones.

**P2 done 2026-12-05:** phone pairing. Each phone gets its own key (`host/devices.py`, `data/devices.json`, hashes
only); the laptop window's "Pair a phone" shows a QR code + 6-digit code (5 minutes, one phone); `/pair` on the
phone; a Phones list with Revoke (disconnects at once); links in messages carry each phone's own key (the server's
per-run internal key is swapped out per phone); the old shared key stays as "Old shared key" until revoked.
Tested with a headless phone and the real laptop window; not yet on the real phones.

**P3 done 2026-12-05:** every profile has its own browser. The first grown-up keeps the browser from before
(`data/browser_profile`, with its sign-ins); everyone else gets `data/profiles/<id>/browser`, signed out at first.
Choosing a profile in the headset restarts the hidden Brave with that person's folder and opens the home page (the
last person's page is never carried over). The desktop app's Family cards have **Sign in…**: a normal Brave window
with that person's browser opens on the laptop; if that person is in the headset, the headset browser waits until
the window closes. Games are shown to everyone by default; the eye on each game in the Library hides it for that
person (hidden games are left out of their Games planet and can't be started). Gallery folders were already per
profile (P1). Tested with a headless phone and the server; not yet on the real phones.

- Profiles on the laptop (`name`, `avatar`/colour, `admin` or restricted, optional PIN), stored in a git-ignored file.
- Per profile: settings now in the phone's browser storage (volume, subtitles, lens, quality memory), Continue Watching, Gallery folders, allowed games, and its own Brave profile (separate sign-ins).
- **Phone pairing**: each phone gets its own device key instead of the one shared access key; the laptop lists paired phones and can remove one; new phones need approval.
- Choosing a profile in the headset (PIN for admin profiles), and switching profile.
- The identity (profile name + a laptop ID) is what the peer link will show to friends later.

## 3. Peer link (multiplayer base)

- A separate port for peers only. The phone page, admin page and keys are **never** reachable from the VPN.
- Host a session / join by address (Radmin IP for now) with an invite or session code.
- Messages: hello (who), presence, leave; then session state (what is playing, position, who controls).
- Clock offset measured between the laptops (for sync).
- Simple test scene: both phones see each other's name/avatar in a shared room.
- Windows asks about the firewall the first time the peer port opens; we do not change firewall settings ourselves.

## 4. Watch-together

- Online videos: each laptop resolves and loads the video itself; only play/pause/seek/position go over the link.
- Local files: the host streams to the friend (limited by the host's upload speed and the MX130 conversion).
- One controller at a time (handover), drift correction.
- Voice (later): phone mic → laptop → peer → friend's phone.

## 5. Desktop admin app

**Round 1 done 2026-12-05** (moved ahead of steps 3-4 at the user's request): `host/admin.py` + `host/admin/index.html`,
a local-only web app (127.0.0.1, per-run key, Host check) in an Edge app window, tray icon (pystray), pages Dashboard,
Remote, Phones, Profiles, Library, Settings (`data/settings.json`), Logs. Still to come: restrictions (sites, time
limits, Tor per profile), installer. (The per-profile browser came with P3.)

- Tray icon: start/stop, open admin, connected phone(s), peers.
- Admin page (laptop only): profiles; restrictions (allowed/blocked sites or allow-list only, time limits, quiet hours, Tor/private window per profile, age setting for Theater/Gallery); folders (which folders each profile sees, hidden folders); games (allowed per profile, add a laptop game by picking its .exe, covers); browser (Brave/Chrome/Edge; Firefox lacks the control protocol we use); "Sign in on the laptop" button (shows that profile's browser on the desktop briefly); phones (paired, battery, sound on phone or laptop); Multiplayer tab.
- Note: site lists alone are not strong parental control; combine with allow-list-only profiles and separate Brave profiles, maybe network filtering later.
- Installer: bundled Python, ffmpeg and yt-dlp; an easier certificate install on the phone; no hand-edited settings files.

## 6. Godot phone app

- Test app first, on the A08: head tracking + our lens settings, the browser panel (JPEG frames from the laptop), one H.264 video, fps and heat compared with the web page.
- **Risk: video.** Godot plays only Ogg Theora by itself (as far as known); hardware H.264/HEVC needs a plugin (Android MediaCodec/ExoPlayer, iOS AVPlayer) or an ffmpeg-based extension.
- Gains: real app install, no certificate step, direct sensors, maybe less iPhone heat; menus become editor scenes.
- iOS (free route, unverified): build on GitHub Actions' free macOS machines, install from Windows with a free Apple ID (re-sign every 7 days). The $99/year developer account is out (free-only rule); a used Mac only as a one-time last resort.

## 7. Later

- Multiplayer in phone games: web builds can only use WebSocket/WebRTC (not ENet), so their messages go through the laptop server.
- Laptop games with their own LAN multiplayer already work over Radmin (each player runs the game on their own laptop).
- Two server copies on one laptop (siblings at home).
- Web VR (WebXR) games running as phone games with our lens, tracking and controller.
- SteamVR games: try PhoneVR/ALVR first (head rotation only, no motion controllers, the MX130 is too weak for most).
- WebRTC peer connections for people without Radmin.

## Open items from earlier rounds

- Phone test of the browser round (`fbc3e1d`): Bilibili page without autoplay; play; the site's full screen with our player bar.
- "Page not the entire screen until reload": not reproduced; need the site and what it looks like.
- Phone check of Perf Round 2 (`dd5605e`), the Desktop/game zero-copy colours, and the A08.
- Games: iPhone overheating (cap resolution and fps for phone games); broken shadows in iPhone game rendering; games not yet tested on the A08.
- Sound sync for videos (skipped).
- Controls feel late on a far / weak Wi-Fi (fine at home): video and controls share one link, so controls wait
  behind video frames. Later: send controls ahead of video, and lower the video quality on its own when the link is slow.
- YouTube captions on a real phone.

## Known issues (pre-release review, 2026-12-08)

- **Game files on the Wi-Fi:** `/play/<game>/...` serves the files of phone games without a paired key, so anyone
  on the same Wi-Fi who guesses a game's link can download its files (and a game hidden from a profile still runs from
  a direct link). Matters only for games added from your own folders that hold other files. Later: a key cookie or
  a file-type allow-list. Left as is for now.
- Browser frames and browser input now need a chosen profile (Home and the profile picker work without one).
