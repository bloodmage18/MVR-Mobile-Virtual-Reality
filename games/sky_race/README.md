# Sky Race

An endless race through the sky in the cockpit of a jet, against five rival jets. The sky changes as you go:
open sky over a sea of clouds, floating islands (with waterfalls), a wide canyon run (pillars, arches, rock
bridges), and a storm (a dark cloud lid, lightning). Day slowly turns to sunset and back. The flying space is
wide (about 80 m across, 40 m high), and there is something around you on every side, above and below.
It gets faster the longer you last.

## Two builds

`launchers\build_sky_race.bat` (Godot 4.7, edit the path at the top) makes both:

| Build | Where | Runs on | In MVR |
|---|---|---|---|
| Web | `data\sky_race_web\` | the phone itself | Games planet: **Sky Race** |
| Windows | `data\sky_race_exe\SkyRace.exe` | the laptop; MVR captures its window and streams it to the headset | Games planet / desktop app Library: **Sky Race (laptop)** |

The laptop build opens a flat 1280x720 window (MVR shows it on a screen in the headset). `SkyRace.exe --stereo`
gives the two-eye view instead.

## Controls

| | Controller | Keyboard (laptop test) |
|---|---|---|
| Fly | left stick | WASD |
| Shoot (rocks break; rival jets spin out and drop back) | RT or A | Space |
| Boost (faster, double points) | LT or B | Shift |
| Barrel roll (a quick dodge to the side; nothing hits you while rolling) | LB / RB | Q / E |
| Pause | Back / View | Esc |
| Recenter | Start | R |
| Look around (no phone) | right stick | arrow keys |

Settings (X in the menu): **Steering** = Controller (the stick flies, your head looks around freely), Head (look
where you want to fly) or Both; **Invert up / down**. Saved on the device, with the best score.

The race starts with 3, 2, 1, GO from the back of the pack. Your place is on the dash. Three hull points; a hit
also costs speed. Gold rings give points and boost. The score is distance (double while boosting) plus rocks,
rings and rivals shot.

## Editing

- `main.tscn`: the jet cockpit, HUD, menu panel, sky (`WorldEnvironment`, `scripts/sky.gd`: day / sunset / storm
  colours, cycle length), the `Rivals` node (`scripts/rivals.gd`: how many, colours, rubber band).
- `sections/*.tscn`: the course pieces, 120 m each, from z = 0 to z = -120 (forward is -Z). Each has a kind
  (clouds, islands, canyon, storm), a difficulty (0 from the start, 1 from about 2 km, 2 from about 6.5 km; set on the `Track` node) and the space
  the jet may fly in (`bound_radius` = half the width of an oval half as tall, `floor_y` for the ground).
  The course runs 3 to 5 pieces of one kind, then changes. Add a new piece to the matching list on the `Track`
  node in `main.tscn`.
- `objects/`: rock (radius), ring, island (radius, depth, trees, waterfall), cloud (size, puffs, flat), pillar
  (height, radius), barrier (size; arch tops and rock bridges), rival (the jet), and the canyon ground
  (`scripts/ground.gd`: flat width, wall height, bumpiness; the ends always line up).
- `tools/make_scenes.py` wrote the first version of all scenes. Running it again **overwrites** them.
- `tools/shots.gd`: screenshots of each section (`Godot --path games/sky_race --script res://tools/shots.gd -- <folder>`).
