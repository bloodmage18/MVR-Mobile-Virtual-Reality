# Launchers

The main app starts with `start.bat` in the project folder. These start everything else. Each one switches to
the project folder first, so they work from anywhere.

| Script | What it does |
|---|---|
| `sign_in.bat` | Opens the hidden browser's profile in a normal Brave window: sign in once, then close it (the server must not be running) |
| `build_game.bat` | Exports the Godot school game for the phone into `data\game_build\` |
| `build_sky_race.bat` | Builds Sky Race twice: the web build for the phone (`data\sky_race_web\`) and `SkyRace.exe` for the laptop, streamed by MVR (`data\sky_race_exe\`) |
| `phone_games_test.bat` | The older phone-rendered test scene and the game at `/game/` (port 8443, so not together with `start.bat`) |
| `play_game.bat` | Runs the school game on the laptop without the Godot editor |
| `start_hmd.bat` | Streams the running Godot game window to the phone over USB (`streaming\hmd_bridge.py`) |
| `start_hmd_nvidia.bat` | Same, rendering on the GeForce MX130 with direct frame push |
| `check_phone.bat` | USB sensor check of the phone |
| `start_home.bat`, `start_home_wifi.bat` | The legacy Godot Home Space (`legacy\home_space\`) |

**Godot path:** the launchers that use Godot 4.7 (`build_game`, `build_sky_race`, `play_game`, `start_hmd_nvidia`,
`start_home*`) have a `set GODOT=...` line at the top. Change it to where Godot is on your machine.
