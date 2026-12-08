# MVR host (laptop server + phone page)

Put the phone in the headset and you float in dark space with a browser window in front of you.
Browse with the Xbox controller. When a video starts, the browser fades away and the video plays on
the phone: normal videos on a big curved cinema screen, 360 and VR180 videos all around you. B takes you back.

The browser is Brave, running hidden on the laptop with its own profile, so you sign in once and stay signed in.
Each person (profile) has a browser of their own: their sign-ins are theirs only. Choosing a person in the headset
switches to their browser (it starts on the home page).
It is a real Brave window parked off the edge of the screen (not on the taskbar): you may see it flash for a
moment when the server starts. Don't minimise or close it from the Task Manager while you browse.

## 1. Sign in once

1. Double-click `launchers\sign_in.bat`.
2. A normal Brave window opens on YouTube. Sign in (and to any other site you want).
3. Close that Brave window. You stay signed in from now on.

Do this again only if a site logs you out. The server and the sign-in window can't run at the same time.
This signs in the first grown-up's browser. For anyone else, use **Sign in…** on their card in the desktop app's
Family planet while MVR runs (close that window when done).

## 2. Start

1. Close `launchers\phone_games_test.bat` if it is running (both use port 8443).
2. Double-click `start.bat` in the project folder.
3. It prints an address like `https://192.168.x.y:8443/?k=...`. Open exactly that address on the phone
   (same Wi-Fi). The `?k=...` part is the access key: without it the page is refused. Don't share it.
4. Tap the start screen, put the phone in the headset. Plug the Xbox controller into the laptop
   (or connect one to the phone).

Everything works with the controller alone. A small window "VR Browser keyboard" also opens on the
laptop if you prefer typing there: a box for the field you clicked, a box for an address or search,
and buttons Back, Home (YouTube), New window, Play in VR. They act on the window you are looking at.

## Desktop app

`start.bat` opens the MVR desktop app in its own window (Microsoft Edge app mode; it only works on this laptop,
never over Wi-Fi). A tray icon (bottom right) reopens it, pairs a phone or stops MVR; closing the window keeps MVR
running.

The app looks like the headset's own Home: the areas are planets on an orbit (arrow keys / mouse, Enter lands,
Esc goes back). In the middle is the headset itself: both lens views with the live browser picture and a small
HUD (who is in it, frame rate, battery, what it shows). The top bar has the people (avatars) and a headset
capsule (battery, fps, what is on show; click for Home / Recentre / Stop). The first start walks through
pairing a phone and the first profile.

| Planet | What you can do |
|---|---|
| Watch | What is playing (progress, Stop), open a link in the headset browser, play the page's video in VR, Continue Watching of the person in the headset (resume in the headset) |
| Browse | Drive the headset browser: address bar, back / forward / reload / home, type into the clicked field, keys (Esc, arrows, play, full screen ...), the live picture, windows (show, close, new, Tor) |
| Library | Per person: Continue Watching (thumbnails, resume, remove), Gallery folders (photo stacks, add with a folder picker, order, remove, find a missing one) and games (covers, play / close a laptop game, add a laptop game (.exe) or a web game folder, the eye shows or hides a game for that person) |
| Family | People (add, edit name / colour / grown-up / PIN, reset settings, delete, **Sign in…** to sites in that person's own browser), phones (pair with a QR code, rename, remove, turn off the old shared key), house rules (coming soon) |
| Settings | Home page and page size (at once); browser sound on the laptop, open the app at start, tray icon, Brave's path (next start); yt-dlp version and **Update**; Stop MVR; Advanced: encoders, addresses and the live log (filter, follow, copy) |

Settings are kept in `data/settings.json`; command-line options still win. `start.bat --no-app` starts without the
app and tray; `--tk-window` brings back the old small window.

## Pairing phones

Every phone has its own key, so you can shut one out without changing the others.

1. In the desktop app press **Pair a phone** (or use the tray icon). It shows a QR code, the address
   (`https://<laptop>:8443/pair`) and a 6-digit code, valid for 5 minutes and for one phone. The start-up text
   prints a code too.
2. Scan the QR code with the phone camera (or open the address and type the code), give the phone a name, press
   **Pair**.
3. The phone opens its own MVR address. Save that one (bookmark, or Add to Home Screen again): it is the phone's
   key. Don't share it.

The **Phones** page shows every paired phone and when it was last seen; **Revoke** shuts a
phone out at once (it is disconnected, and its links stop working). **Old shared key** is the address from before
pairing (the start-up text still prints it while it is allowed): pair your phones, then revoke it.
Paired phones live in `data/devices.json` (only a hash of each key is kept).

## Profiles

Everyone who uses the headset can have a profile: own player settings (volume, subtitles, theater seating, home
theme, screen distance and size), own Continue Watching and own Gallery favourites. The lens setting stays with
the phone (it belongs to the headset).

- **First start**: with one profile and no PIN nothing is asked. With more profiles a "Who's watching?" screen
  appears; the phone remembers your choice, so next time it opens straight into your profile.
- **Switch**: in Home press **X**. d-pad = choose, A = open, B = back.
- **Add / edit** (admin profiles only): the **+ Add** card, or **X** on a profile. Name (A = keyboard), colour,
  admin (can add and edit profiles), PIN (A = set, X = remove), Save. Delete asks for A twice and also removes
  that profile's Continue Watching.
- **PIN**: 4 digits, entered with the d-pad. Asked once per phone; after a PIN change, again. 5 wrong tries lock
  the profile for a minute.
- The first profile, "Me" (admin), took over the Continue Watching and Gallery favourites you had before.
  Profiles live in `data/profiles.json` and `data/profiles/<id>/`.

## Controls

| Button | Browsing | Watching a video (VR) | Keyboard open |
|---|---|---|---|
| A | click (page, tabs, address bar) | button under the ring / highlighted, else play/pause | press key (ring on the page or tabs: click there) |
| B | back (cancels a video that is getting ready) | back to the browser | close keyboard |
| X | play this page's video in VR | show / hide the player bar | backspace |
| Y | reload | next projection (fixes split / bent videos) | space |
| LB / RB | back (hold LB: new Tor window) / forward | move the player-bar highlight | shift / symbols |
| LT / RT | previous / next window | | caret left / right (close the keyboard to switch windows) |
| L3 (press left stick) | keyboard on / off | keyboard on / off | close keyboard |
| R3 (press right stick) | new window (hold: close window) | move / resize the big screen | nothing (close the keyboard first) |
| Left stick | scroll | screen size (flat videos) | move key highlight |
| D-pad up/down | scroll | | move key highlight |
| D-pad left/right | arrow keys | −10 s / +10 s | move key highlight |
| Right stick | nudge the pointer | turn the view | nudge the pointer |
| Start | tap: re-centre the view (also up/down); hold 1 s: Home (planets) | same | enter / go |
| View (Back) | lens settings (a card in both eyes: d-pad tunes, Y resets, A/B/View close) | lens settings | lens settings |

You point by looking: a small ring shows where you point. Touch: tap = click / play-pause, double tap = re-centre, drag = turn.
The top of the browser shows which controller is active ("Pad: laptop", "Pad: phone ..." or "No controller").

## Keyboard and windows

- Click a text field (search box, login form) and the keyboard opens by itself; L3 opens or closes it anywhere.
- With no text field selected, the keyboard types an address or search words; Start (or the Go key) goes there.
- R3 opens a new window with the address bar and keyboard ready. LT / RT switch windows, hold R3 to close one.
  Links that open in a new tab show up as a new window too. Up to 6 windows.
- Above the page: the windows (A on a tab switches, × closes, + opens one) and the address bar
  (◀ ▶ ⟳, the address, ⌨). Pop-ups that open by themselves are closed.

## Private window with Tor

Brave's own **"New private window with Tor"** (the same as Alt+Shift+N in Brave) works from the headset:

- Open one with the purple **Tor** button next to **+** in the window strip, or **hold LB** (about 1 s; a short
  LB press is still "back"). The server presses Alt+Shift+N in the hidden Brave, so the laptop's focus jumps
  to Brave for a split second.
- Tor windows have a purple **Tor** label in the strip and the address bar. The first one says
  **"Connecting to Tor…"** until Tor is up (10-30 s, sometimes longer); then type an address as usual.
- They count towards the 6 windows. Close them like any window (× or hold R3). Brave forgets everything
  from them when the last Tor window closes.
- **Limits:** it is slower than normal browsing (all traffic goes through Tor), Brave's Tor protections
  apply (some sites block Tor or show captchas), you are not signed in to anything there.
- **Videos in a Tor window are not streamed to the phone** (that would fetch them from the laptop's own
  connection and show your real IP). X shows the browser picture on the cinema screen instead (sound on the
  phone, see Sound); it can be choppy.
- No cookies of a Tor window are ever used by the server, and Tor-window addresses are not written to the log.
  The server's page helpers (video and text-field detection) run hidden from the sites in a Tor window, so a
  site cannot tell this setup apart from any other Brave Tor window. If Brave restarts by itself, the page
  of a Tor window is not reopened (the restarted window is the normal, signed-in one).
- A site's own full-screen button works here too: the player fills the big screen (Brave's real full screen is
  ended at once, so the hidden window doesn't stay on the laptop's monitor; you may see a very short flash).
- Tor windows need the normal mode: they are not available when the server runs with `--headless`
  (the old hidden mode without a real window, kept as a fallback: `python host\server.py --headless`).

## Home (planets)

The planets are the first thing you see after the start tap (`?start=browser` in the address skips that).
Hold **Start** for about a second: the browser fades away and you float in space with your apps as planets
in front of you (two rows of three). Look at one (or move with the d-pad) and press **A**; holding Start
again closes it (B stays Home).

**Themes** (press **Y** while the planets are open; your choice is remembered):
- **Arc**: two rows of three in front of you.
- **Solar system**: you are the sun, the apps orbit around you. Spin it with the left stick or LB / RB (hold
  longer = faster); let go and it coasts, slows down and settles with an app in front of you. The one in front
  is chosen (or the one you look at); d-pad left / right = one app along.
- **Tree**: the apps on the branches of a glowing tree: Web (Browser, Tor), Media (Gallery, Theater),
  Laptop (Desktop, Games). Look at one or use the d-pad (up / down = branch, left / right = side).

- **Browser**: back to the browser (also leaves a video).
- **Tor**: opens a new private window with Tor.
- **Desktop**: the laptop's screen on the big screen (sharp 1080p, 30 fps; the laptop's Intel GPU compresses it,
  about 13 % of the laptop's CPU). You drive the laptop's **real** mouse and keyboard: look = mouse pointer,
  A = click, X = right click, left stick = scroll, L3 = keyboard (types into the laptop), R3 = move / resize
  the screen, B = back. All the laptop's sound plays on the phone meanwhile (not only Brave's). Someone at the
  laptop sees the mouse move by itself. Windows' admin prompts ("Do you want to allow…") show black: answer
  them on the laptop.
- **Gallery**: the laptop's Pictures and Videos folders as a grid of thumbnails. Look at one (or d-pad), A opens
  it: a folder opens, a picture fills the big screen (◀ ▶ / LB RB = previous / next, R3 = move / resize,
  B = back to the grid), a video plays in the video player (360 / 3D detected like other videos, Y fixes it;
  B = back to the gallery). The left stick scrolls the list (the d-pad highlight
  pulls it along, LB / RB jump a screenful), B goes up a folder (from the folder list: closes the gallery).
  **This PC** (on the folder list): Desktop, Downloads, Documents and every drive, to find pictures and videos
  anywhere on the laptop (hidden folders are shown faded; Windows' own system folders are left out). **X on a folder pins it** to the main list (★);
  X on a pinned one removes it. Pins are kept in `data/gallery.json` (git-ignored; you can also
  edit it: `{"folders": ["D:/Photos", "E:/Videos"]}`).
  Previews are kept in `cache\thumbs`.
  **This phone** (last tile of the folder list): photos and videos from the phone itself. The first time (and
  with **Choose…**) take the phone out and **tap the screen**: the phone's own photo picker opens (browsers only
  open it from a real touch). Pick, put the phone back. The files never leave the phone; the list is forgotten
  when the page reloads.
- **Any video file in the Gallery**: MP4 / WebM play as they are. MKV, WEBRips, AVI, TS, WMV ... and files
  with HEVC (x265), 10-bit picture or AC3 / E-AC3 / DTS sound are streamed by the laptop as MP4 the phone can
  play: an H.264 picture is only repacked (very light), anything else is converted to H.264 by the laptop's
  Intel GPU while it plays (a few seconds to start). Jumping anywhere works (the stream restarts there).
- **Games**: games the phone runs itself, in a grid (A = play, B = Home). The school game (built with
  `launchers/build_game.bat`) is listed when it exists; add your own Godot web exports to
  `data/games.json` (`{"games": [{"name": "My game", "dir": "D:/Builds/my_game_web"}]}`; optional
  `"cover"` image, else `cover.png` or Godot's splash in that folder). Export with **Thread Support off**. The game
  runs inside this page (no second tap screen; the controller plugged into the laptop works in it). In a game:
  **hold Start** = back Home, tap Start = re-centre.
  **Laptop games**: a `games.json` entry with `"exe"` instead of `"dir"`
  (`{"name": "Hollow Knight", "exe": "D:/Games/Hollow Knight/hollow_knight.exe", "window": "Hollow Knight"}`;
  `"window"` = a title pattern, for games started through a launcher). A starts it on the laptop (or goes back to
  it), brings it to the front and shows only its window on the big screen, with all of the laptop's sound. The
  controller plugged into the laptop plays the game: the phone only listens for **hold Start** (= back to Games;
  the game keeps running, its tile says so) and tap Start (re-centre). **X** on a running game's tile closes it.
  Use windowed or borderless full screen (exclusive full screen can't be captured).
- **Volume**: **LT** quieter, **RT** louder (10 % steps, remembered), in videos, on the big screen, Home, Theater,
  Gallery and Games (the browser keeps LT / RT for switching windows). It sets the level of the phone's videos,
  the laptop's sound (browser, desktop, laptop games) and phone games (the level when they start).
- **Subtitles**: gallery videos use `.srt` / `.vtt` / `.ass` files next to them (`Movie.srt`, `Movie.en.srt`,
  `Movie.English.forced.srt` ...) and the text subtitle tracks inside MKV / MP4 files (picture subtitles such as
  PGS are not supported); YouTube videos get their own subtitles and the automatic captions. The lines show at
  the bottom of the big screen (above the player bar while it shows). **CC** on the player bar or **d-pad ↑**
  opens the card: **Track** (or Off), **Timing** (+ = text later; hold = faster, Y = back to 0), **Size**. The
  track language, on/off and size are remembered.
- **Theater**: a modern dark cinema around the big screen: a starry ceiling, dark slat walls with light strips,
  and the room picks up the colours of what is playing. A menu in front of you: **Seating** (Chairs / Grass /
  Empty, ◀ ▶), **Watch from the Gallery**. R3 = screen distance and size, B = close. The room is only for
  videos started here (Now showing, or the Gallery from this menu); videos from the browser play in the
  floating space.
  Choices are remembered.
  **Now showing** on the big screen: the videos you watched (gallery files and web videos; never Tor windows),
  unfinished ones first with **Continue** and a progress bar. A = play from where you stopped (watched to the
  end: from the start), B in the video = back to Now showing, X = remove it from the list, d-pad down = the
  settings card. Kept in `cache\watch.json`.
- **Games**: coming soon.

The phone draws the planets itself, so they cost the laptop nothing. **B in an app** (Gallery, Theater, Desktop)
goes back step by step and finally **Home** (the planets); B on Home stays Home (open the Browser planet to browse).

## Full screen and the big screen

- **A site's own full-screen button** (or F, or a double-click on a player) puts that player on the big
  screen, full screen only (no page scrollbar; the site's own controls stay hidden) with **the player bar**:
  A = play / pause, d-pad ←→ = 10 s, the seek bar, Y = display format (3D side by side, 360 ...), screen
  size, X = hide the bar. It also works for embedded players (a video from another site inside a page). The
  site's exit button or Esc brings you back to the browser; so does B.
- **No autoplay**: a video that starts by itself when a page opens (Bilibili, news sites ...) is paused and
  waits for you: press play on the page (or X = Play in VR).
- **Wide pages** (Bilibili's layout needs more width than the page area) are zoomed out just enough to fit.
- **R3 on the big screen** (live page or a flat video): move the screen with the left stick or d-pad:
  up / down = farther / closer, left / right = smaller / bigger. R3 or B = done. It is remembered.
- **Start re-centres up/down too**: where you look becomes straight ahead, also when you lie down or recline.

## Videos

- Videos are **streamed**: they start after a moment (1-2 s on a YouTube page that has been open for a few
  seconds, about 8 s otherwise) and you can jump anywhere. Nothing is downloaded.
- The phone gets the best quality it can play smoothly (up to 4K/8K for 360 and VR180 if the phone can decode it).
- 3D videos (side by side, top/bottom, VR180, 3D 360) are detected; if one still looks split, press Y.
  Your choice is remembered for that video.
- Sites the phone can't stream: the laptop downloads the video first (with a progress bar), or, for
  protected video, the phone shows the live browser picture on the cinema screen, with the site's own player controls.
- When you go back with B, the browser video jumps to where you stopped watching.

## Sound

- **All browser sound plays on the phone** (earbuds): pages, sites that play on the cinema screen, Tor windows.
  Only Brave's own sound is captured on the laptop (Windows 10 2004+ "process loopback"), never other apps or
  the microphone, and it never touches the network, so it is safe for Tor windows.
- While a phone is connected the **laptop speakers are muted**; they are unmuted when the phone disconnects or
  the server stops (also after a crash: the next start unmutes them).
- The helper `audio_capture.exe` is built automatically on first use from `audio_capture.cs` with the C#
  compiler that comes with Windows (into `cache\`).
- `--laptop-sound` keeps the sound on the laptop (the old way); `?audio=0` in the phone address turns it off
  for that phone.
- Delay is about 0.1-0.2 s, close to the browser picture's own delay.

## Performance (low-end phones)

- **Video quality memory:** when a phone can't keep up with a video quality (e.g. the A08 with 4K), it
  remembers that for 14 days and starts the next videos one step lower (1440p) instead of stuttering first.

- **Auto resolution:** when the phone can't keep up (it gets warm, or a heavy video plays), it draws fewer
  pixels (scale 1 -> 0.85 -> 0.72 -> 0.6) instead of stuttering, and goes back up after a long smooth spell.
  If fewer pixels don't help (battery saver's 60 Hz cap, iPhone Low Power Mode's 30 fps), it goes back to full
  sharpness and stays there. `?scale=0.8` in the address
  fixes the scale.
- **Background windows pause:** 15 s after you leave a window it is paused on the laptop (its scripts and
  animations stop); it wakes up when you switch back. `--no-freeze` keeps them running.
- **Measurements:** the phone sends a sample every 5 s to `data/perf.log` (fps, the screen's refresh
  rate, render scale, frame times, video frames dropped, battery, laptop CPU, Brave memory, windows open/paused),
  and the server window prints a `[perf]` line every minute. The debug HUD shows "fps of Hz" and the scale.

## Troubleshooting

- **"Port 8443 is already in use"**: `launchers\phone_games_test.bat` (or another copy of this server) is still open. Close it.
- **"the sign-in Brave window is still open"**: close the Brave window that `login.bat` opened.
- **Phone says the page is not safe / certificate warning**: install the certificate once from
  `https://<laptop-ip>:8443/ca.crt` (same as for the phone_host test).
- **403 / "access key"**: open the full address including `?k=...`.
- **Not signed in on YouTube**: stop the server, run `login.bat`, sign in, close Brave, start again.
- **Tor window says "Brave did not open a Tor window"**: Tor may be switched off in Brave (Settings → Privacy →
  Private window with Tor); turn it on with `login.bat`. If it keeps "Connecting to Tor…" for minutes, close it
  and open a new one (some networks block Tor).
- **A Brave window appears on the laptop screen**: the server moves it back by itself; if one stays, restart the server.
- **"No controller"**: orange = the laptop sees no controller (plug it in, or pair it with the phone);
  red = the phone lost the connection to the laptop. "Pad: phone" means the phone's own Bluetooth pad is used.
- **Video stutters (e.g. on the Galaxy A08)**: when the phone drops frames for about 10 s it switches to a lower
  quality by itself. Phones never get more than 4K-wide video (8K would run out of memory).
- **360 / 3D video looks bent or split**: press Y until it looks right (it is remembered).
- **The picture is doubled or blurry**: press View and adjust the lens settings with the d-pad.
- **Video has no sound on the phone**: tap the phone screen once (iPhones need a tap before sound).
- Old downloaded videos in `data/cache\*.mp4` are no longer needed: delete them to free space
  (the small `.json` files remember your 3D/360 choices).
- Your logins live in `data/browser_profile\` (only your Windows account can open it). Delete the folder to sign out everywhere.
