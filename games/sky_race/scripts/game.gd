extends Node3D
## Sky Race: an endless race through the sky against rival jets. The sky changes as you go (open clouds,
## floating islands, a canyon run, a storm) and day slowly turns to sunset and back.
## This script runs the game flow (menu, countdown, race, pause, settings, game over), the cockpit HUD and the sounds.
## The jet (ship.gd) flies, shoots and rolls; the course (track.gd) streams toward it; rivals.gd races the others;
## sky.gd colours the sky.
##
## Controller: left stick fly, RT / A shoot, LT / B boost, LB / RB barrel roll, Back (View) = pause, Start = recenter.
## Menus: A select, B back, X settings, stick / d-pad up-down to choose, left-right to change.
## Keyboard (laptop test): WASD fly, arrows look, Space shoot, Shift boost, Q / E roll, Esc pause, Enter select,
## Tab settings, Backspace back, R recenter. F2 = stereo off/on (from hmd_stereo.gd).

enum State { MENU, COUNTDOWN, PLAY, PAUSE, OVER, SETTINGS }

const SAVE_PATH := "user://sky_race.cfg"
const STEER_NAMES: Array[String] = ["Controller", "Head", "Both"]
const STEER_HELP: Array[String] = [
	"Fly with the left stick.\nLook around freely.",
	"Look where you want to fly.\nNo stick needed.",
	"Stick or head, either one.",
]
const SECTION_NAMES := {"clouds": "OPEN SKY", "islands": "FLOATING ISLANDS", "canyon": "CANYON RUN", "storm": "STORM AHEAD"}
const PLACES: Array[String] = ["1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th"]

@export var start_speed := 45.0         ## m/s
@export var max_speed := 120.0
@export var speed_gain := 0.25          ## m/s more for every second of flight
@export var boost_factor := 1.7
@export var menu_speed := 14.0

@onready var ship: Node3D = $Ship
@onready var track: Node3D = $Track
@onready var streaks: Node = $Streaks
@onready var panel: Label3D = $Ship/Panel
@onready var panel_back: MeshInstance3D = $Ship/PanelBack
@onready var message: Label3D = $Ship/Message
@onready var score_label: Label3D = $Ship/Cockpit/Dash/Score
@onready var speed_label: Label3D = $Ship/Cockpit/Dash/Speed
@onready var boost_pivot: Node3D = $Ship/Cockpit/Dash/BoostPivot
@onready var boost_bar: MeshInstance3D = $Ship/Cockpit/Dash/BoostPivot/BoostBar
@onready var place_label: Label3D = $Ship/Cockpit/Dash/Place
@onready var rivals: Node3D = $Rivals
@onready var sky: WorldEnvironment = $WorldEnvironment

var state := State.MENU
var steering := 0
var invert_y := false
var best := 0
var score := 0.0
var elapsed := 0.0
var speed := 0.0

var _settings_return := State.MENU
var _row := 0
var _announced := ""
var _new_best := false
var _over_time := 0.0
var _msg_time := 0.0
var _in := {}
var _was := {}
var _hull_lights: Array[MeshInstance3D] = []
var _hull_on: StandardMaterial3D
var _hull_off: StandardMaterial3D
var _sfx := {}
var _engine: AudioStreamPlayer
var _countdown := 0.0
var _place := 6


func _ready() -> void:
	_laptop_window()
	_load()
	for n in ["Hull1", "Hull2", "Hull3"]:
		_hull_lights.append(get_node("Ship/Cockpit/Dash/" + n) as MeshInstance3D)
	_hull_on = _unshaded(Color(0.35, 1.0, 0.5))
	_hull_off = _unshaded(Color(0.35, 0.06, 0.05))
	boost_bar.material_override = _unshaded(Color(0.35, 0.8, 1.0))
	ship.hit.connect(_on_hit)
	ship.destroyed.connect(_on_destroyed)
	ship.scored.connect(_on_scored)
	ship.fired.connect(func() -> void: _play("laser", -10.0))
	ship.rolled.connect(func() -> void: _play("whoosh", -4.0))
	sky.lightning.connect(func() -> void: _play("thunder", -3.0))
	_make_sounds()
	_apply_settings()
	track.reset(true)
	rivals.reset(true)
	_set_state(State.MENU)


func _physics_process(delta: float) -> void:
	_read_input()
	match state:
		State.MENU:
			_cruise(menu_speed, delta)
			if _pressed("confirm"):
				_start()
			elif _pressed("settings"):
				_open_settings()
		State.COUNTDOWN:
			_count(delta)
		State.PLAY:
			_fly(delta)
		State.PAUSE:
			if _pressed("confirm") or _pressed("pause"):
				_set_state(State.PLAY)
			elif _pressed("settings"):
				_open_settings()
			elif _pressed("back"):
				_to_menu()
		State.OVER:
			_cruise(0.0, delta)
			_over_time += delta
			if _over_time > 1.2:
				if _pressed("confirm"):
					_start()
				elif _pressed("back"):
					_to_menu()
		State.SETTINGS:
			_cruise(menu_speed if _settings_return == State.MENU else 0.0, delta)
			_settings_tick()
	sky.storm_target = 1.0 if track.kind_at(-30.0) == "storm" else 0.0
	sky.update(track.distance, delta)
	_update_hud(delta)


## The laptop build (SkyRace.exe): MVR captures this window and streams it to the headset as a screen,
## so it runs as one flat 16:9 picture. Start it with --stereo for the two-eye view instead.
func _laptop_window() -> void:
	if OS.has_feature("web") or OS.has_feature("editor"):
		return
	var args := OS.get_cmdline_args() + OS.get_cmdline_user_args()
	if args.has("--stereo"):                       # the window opens at 1280x720 (project.godot); stereo wants 1600x720
		DisplayServer.window_set_size(Vector2i(1600, 720))
		return
	var stereo := get_node_or_null("HMDStereo")
	if stereo:
		stereo.set("enabled", false)
		stereo.call("_apply")


# ---------------------------------------------------------------- flight

func _start() -> void:
	score = 0.0
	elapsed = 0.0
	speed = 0.0
	_announced = ""
	_new_best = false
	track.reset(false)
	rivals.reset(false)
	sky.reset()
	ship.reset()
	ship.bound_radius = 40.0
	ship.floor_y = -14.0
	ship.recenter()
	_place = rivals.place(0.0)
	_countdown = 3.0
	_set_state(State.COUNTDOWN)
	_show_message("3", 0.9)
	_play("ring", -6.0)


func _to_menu() -> void:
	ship.reset()
	track.reset(true)
	rivals.reset(true)
	_set_state(State.MENU)


## 3, 2, 1, GO: everyone waits on the line, then the race starts.
func _count(delta: float) -> void:
	var before := ceili(_countdown)
	_countdown -= delta
	var now := ceili(_countdown)
	if now != before:
		if now > 0:
			_show_message(str(now), 0.9)
			_play("ring", -6.0)
		else:
			_show_message("GO!", 1.2)
			_play("ring", 0.0)
			speed = start_speed * 0.5
			_set_state(State.PLAY)
	streaks.set("speed", 0.0)


func _fly(delta: float) -> void:
	if _pressed("pause"):
		_set_state(State.PAUSE)
		return
	elapsed += delta
	var base := minf(start_speed + elapsed * speed_gain, max_speed)
	var target: float = base * (boost_factor if ship.boosting else 1.0)
	speed = move_toward(speed, target, 70.0 * delta)
	var step := speed * delta
	track.move(step)
	streaks.set("speed", speed)
	ship.world_speed = speed
	score += step * 0.1 * (2.0 if ship.boosting else 1.0)
	rivals.update(delta, base, track.distance, ship.bound_radius, ship.floor_y, Vector2(ship.position.x, ship.position.y))
	var p: int = rivals.place(track.distance)
	if p < _place:
		_show_message("OVERTAKE!  %s" % PLACES[p - 1], 1.4)
		_play("ring", -8.0)
	_place = p
	ship.bound_radius = lerpf(ship.bound_radius, track.radius_ahead(speed * 1.2), 1.0 - exp(-3.0 * delta))
	var fl: float = track.floor_ahead(speed * 1.2)
	ship.floor_y = lerpf(ship.floor_y, fl, 1.0 - exp(-3.0 * delta))   # ground coming: the ship is lifted gently
	var coming: String = track.kind_at(-speed * 2.0)          # announce the next section 2 s ahead
	if coming != "" and coming != _announced:
		if _announced != "":
			_show_message(str(SECTION_NAMES.get(coming, coming)), 2.0)
		_announced = coming


func _cruise(target: float, delta: float) -> void:
	speed = move_toward(speed, target, 40.0 * delta)
	track.move(speed * delta)
	streaks.set("speed", speed)
	ship.world_speed = speed


func _on_hit(_hull: int) -> void:
	_play("hit", -2.0)
	speed *= 0.6                                   # a hit costs speed: the rivals get away


func _on_destroyed() -> void:
	_play("boom", 0.0)
	_play("hit", 0.0)
	if int(score) > best:
		best = int(score)
		_new_best = true
		_save()
	_over_time = 0.0
	_set_state(State.OVER)


func _on_scored(points: int, sound: String) -> void:
	if state != State.PLAY:                        # a shot landing after the jet went down or during pause
		return
	score += points
	_play(sound, -4.0)


# ---------------------------------------------------------------- menus

func _set_state(s: State) -> void:
	state = s
	ship.active = s == State.PLAY
	panel.visible = s != State.PLAY
	panel_back.visible = panel.visible
	_refresh_panel()


func _refresh_panel() -> void:
	var t := ""
	match state:
		State.MENU:
			t = "SKY RACE\n\nA   Race\nX   Settings"
			if best > 0:
				t += "\n\nBest  %d" % best
		State.PAUSE:
			t = "PAUSED\n\nA   Resume\nX   Settings\nB   Quit to menu"
		State.OVER:
			t = "JET DOWN\n\n%s place   ·   %d m\nScore  %d\nBest  %d%s\n\nA   Race again\nB   Menu" % [
				PLACES[_place - 1], int(track.distance), int(score), best, "   NEW!" if _new_best else ""]
		State.SETTINGS:
			var rows: Array[String] = [
				"Steering    <  %s  >" % STEER_NAMES[steering],
				"Invert up / down    %s" % ("On" if invert_y else "Off"),
				"Done",
			]
			t = "SETTINGS\n\n"
			for i in rows.size():
				t += ("> " if i == _row else "   ") + rows[i] + ("  <" if i == _row else "   ") + "\n"
			t += "\n" + STEER_HELP[steering]
	panel.text = t


func _open_settings() -> void:
	_settings_return = state
	_row = 0
	_set_state(State.SETTINGS)


func _settings_tick() -> void:
	var changed := false
	if _pressed("up"):
		_row = (_row + 2) % 3
	elif _pressed("down"):
		_row = (_row + 1) % 3
	elif _pressed("back") or (_pressed("confirm") and _row == 2):
		_set_state(_settings_return)
		return
	elif _row == 0 and (_pressed("right") or _pressed("confirm")):
		steering = (steering + 1) % 3
		changed = true
	elif _row == 0 and _pressed("left"):
		steering = (steering + 2) % 3
		changed = true
	elif _row == 1 and (_pressed("left") or _pressed("right") or _pressed("confirm")):
		invert_y = not invert_y
		changed = true
	if changed:
		_apply_settings()
		_save()
	_refresh_panel()


func _apply_settings() -> void:
	ship.steering = steering
	ship.invert_y = invert_y


# ---------------------------------------------------------------- HUD

func _update_hud(delta: float) -> void:
	score_label.text = str(int(score))
	place_label.text = "%s / %d" % [PLACES[clampi(_place, 1, 8) - 1], rivals.count + 1] if not rivals.racers.is_empty() else ""
	speed_label.text = "%d\nm/s" % int(speed)
	boost_pivot.scale.x = maxf(ship.boost, 0.001)
	(boost_bar.material_override as StandardMaterial3D).albedo_color = Color(1.0, 0.75, 0.3) if ship.boosting else Color(0.35, 0.8, 1.0)
	for i in _hull_lights.size():
		_hull_lights[i].material_override = _hull_on if i < ship.hull else _hull_off
	if _msg_time > 0.0:
		_msg_time -= delta
		var a := clampf(_msg_time * 2.0, 0.0, 1.0)
		message.modulate.a = a
		message.outline_modulate.a = a
		message.visible = _msg_time > 0.0
	if _engine:
		_engine.pitch_scale = 0.55 + speed / 170.0
		_engine.volume_db = -30.0 if state != State.PLAY else (-12.0 if ship.boosting else -17.0)


func _show_message(text: String, seconds: float) -> void:
	message.text = text
	message.visible = true
	_msg_time = seconds


func _unshaded(c: Color) -> StandardMaterial3D:
	var m := StandardMaterial3D.new()
	m.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	m.albedo_color = c
	return m


# ---------------------------------------------------------------- input (menus)

func _read_input() -> void:
	_was = _in.duplicate()
	var ly := Input.get_joy_axis(0, JOY_AXIS_LEFT_Y)
	var lx := Input.get_joy_axis(0, JOY_AXIS_LEFT_X)
	_in = {
		"confirm": _joy(JOY_BUTTON_A) or Input.is_key_pressed(KEY_ENTER),
		"back": _joy(JOY_BUTTON_B) or Input.is_key_pressed(KEY_BACKSPACE),
		"settings": _joy(JOY_BUTTON_X) or Input.is_key_pressed(KEY_TAB),
		"pause": _joy(JOY_BUTTON_BACK) or Input.is_key_pressed(KEY_ESCAPE) or Input.is_key_pressed(KEY_P),
		"up": _joy(JOY_BUTTON_DPAD_UP) or ly < -0.6 or Input.is_key_pressed(KEY_UP) or Input.is_key_pressed(KEY_W),
		"down": _joy(JOY_BUTTON_DPAD_DOWN) or ly > 0.6 or Input.is_key_pressed(KEY_DOWN) or Input.is_key_pressed(KEY_S),
		"left": _joy(JOY_BUTTON_DPAD_LEFT) or lx < -0.6 or Input.is_key_pressed(KEY_LEFT) or Input.is_key_pressed(KEY_A),
		"right": _joy(JOY_BUTTON_DPAD_RIGHT) or lx > 0.6 or Input.is_key_pressed(KEY_RIGHT) or Input.is_key_pressed(KEY_D),
	}


func _pressed(name: String) -> bool:
	return bool(_in.get(name, false)) and not bool(_was.get(name, false))


func _joy(b: JoyButton) -> bool:
	return Input.is_joy_button_pressed(0, b)


# ---------------------------------------------------------------- save

func _save() -> void:
	var cfg := ConfigFile.new()
	cfg.set_value("game", "steering", steering)
	cfg.set_value("game", "invert_y", invert_y)
	cfg.set_value("game", "best", best)
	cfg.save(SAVE_PATH)


func _load() -> void:
	var cfg := ConfigFile.new()
	if cfg.load(SAVE_PATH) != OK:
		return
	steering = clampi(int(cfg.get_value("game", "steering", 0)), 0, 2)
	invert_y = bool(cfg.get_value("game", "invert_y", false))
	best = int(cfg.get_value("game", "best", 0))


# ---------------------------------------------------------------- sound (made here, no sound files)

const RATE := 22050


func _make_sounds() -> void:
	_sfx["laser"] = _player(_laser(), 4)
	_sfx["boom"] = _player(_noise_burst(0.8, 0.08, 5.0, 0.0), 3)
	_sfx["hit"] = _player(_noise_burst(0.45, 0.03, 6.0, 70.0), 2)
	_sfx["ring"] = _player(_chime(), 3)
	_sfx["whoosh"] = _player(_whoosh(), 2)
	_sfx["thunder"] = _player(_noise_burst(2.2, 0.012, 1.6, 38.0), 2)
	_engine = _player(_engine_loop(), 1)
	_engine.volume_db = -30.0
	_engine.play()


func _player(stream: AudioStreamWAV, voices: int) -> AudioStreamPlayer:
	var p := AudioStreamPlayer.new()
	p.stream = stream
	p.max_polyphony = voices
	add_child(p)
	return p


func _play(name: String, db: float) -> void:
	var p := _sfx.get(name) as AudioStreamPlayer
	if p:
		p.volume_db = db
		p.play()


func _wav(samples: PackedFloat32Array, loop := false) -> AudioStreamWAV:
	var data := PackedByteArray()
	data.resize(samples.size() * 2)
	for i in samples.size():
		data.encode_s16(i * 2, int(clampf(samples[i], -1.0, 1.0) * 32767.0))
	var w := AudioStreamWAV.new()
	w.format = AudioStreamWAV.FORMAT_16_BITS
	w.mix_rate = RATE
	w.stereo = false
	w.data = data
	if loop:
		w.loop_mode = AudioStreamWAV.LOOP_FORWARD
		w.loop_end = samples.size()
	return w


func _laser() -> AudioStreamWAV:
	var d := 0.14
	var n := int(d * RATE)
	var s := PackedFloat32Array()
	s.resize(n)
	var ph := 0.0
	for i in n:
		var t := float(i) / RATE
		ph += lerpf(1500.0, 280.0, t / d) / RATE
		s[i] = (0.5 if fmod(ph, 1.0) < 0.5 else -0.5) * pow(1.0 - t / d, 2.0)
	return _wav(s)


## Filtered noise with a falling envelope; tone > 0 adds a low thump.
func _noise_burst(d: float, cutoff: float, decay: float, tone: float) -> AudioStreamWAV:
	var n := int(d * RATE)
	var s := PackedFloat32Array()
	s.resize(n)
	var y := 0.0
	for i in n:
		var t := float(i) / RATE
		y += (randf_range(-1.0, 1.0) - y) * cutoff
		var v := y * 3.0
		if tone > 0.0:
			v += 0.6 * sin(TAU * tone * t * (1.0 - t * 0.5))
		s[i] = v * exp(-t * decay)
	return _wav(s)


func _whoosh() -> AudioStreamWAV:
	var d := 0.6
	var n := int(d * RATE)
	var s := PackedFloat32Array()
	s.resize(n)
	var y := 0.0
	for i in n:
		var t := float(i) / RATE
		var k := lerpf(0.02, 0.25, sin(PI * t / d))           # the filter opens and closes: a swoosh
		y += (randf_range(-1.0, 1.0) - y) * k
		s[i] = y * 1.6 * sin(PI * t / d)
	return _wav(s)


func _chime() -> AudioStreamWAV:
	var d := 0.32
	var n := int(d * RATE)
	var s := PackedFloat32Array()
	s.resize(n)
	for i in n:
		var t := float(i) / RATE
		var f := 880.0 if t < 0.08 else 1320.0
		s[i] = 0.45 * sin(TAU * f * t) * exp(-t * 7.0)
	return _wav(s)


func _engine_loop() -> AudioStreamWAV:
	var n := RATE                    # 1 s; 55 Hz fits a whole number of times, so the loop is seamless
	var s := PackedFloat32Array()
	s.resize(n)
	var y := 0.0
	for i in n:
		var t := float(i) / RATE
		y += (randf_range(-1.0, 1.0) - y) * 0.02
		s[i] = y * 2.5 + 0.22 * sin(TAU * 55.0 * t) + 0.1 * sin(TAU * 110.0 * t)
	return _wav(s, true)
