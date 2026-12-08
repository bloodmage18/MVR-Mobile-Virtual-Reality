extends Node
## Autoload. Web build on the phone: the laptop's Xbox controller arrives from the page
## (window.hmdPadStr = "pad,buttons,lx,ly,rx,ry,lt,rt", see phone_games/pad_relay.py) and is fed to
## Godot as a normal joypad (device 0), so Input.get_joy_axis / is_joy_button_pressed just work.
## On the laptop (not web) this does nothing: the controller is read directly.

var _web := OS.has_feature("web")
var _buttons := 0
var _axes := [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
var _on := false
var _full_timer := 0.0   # <= 0: next update re-sends everything (Input state outlives scene reloads)


func _ready() -> void:
	process_priority = -100          # before the game reads the controller
	process_physics_priority = -100
	set_physics_process(_web)


func _physics_process(_delta: float) -> void:
	var v = JavaScriptBridge.eval("window.hmdPadStr || ''", true)
	if not (v is String) or not v.begins_with("pad,"):
		v = "pad,none"
	var p: PackedStringArray = v.split(",")
	if p.size() < 8:          # "pad,none": laptop controller gone -> release everything once
		if _on:
			_on = false
			_feed(0, [0.0, 0.0, 0.0, 0.0, 0.0, 0.0])
		return
	if not _on:
		_on = true
		print("[pad] laptop controller relay active")
	var axes := []
	for i in range(2, 8):
		axes.append(p[i].to_float())
	_feed(p[1].to_int(), axes)


func _feed(buttons: int, axes: Array) -> void:
	_full_timer -= get_physics_process_delta_time()
	var full := _full_timer <= 0.0
	if full:
		_full_timer = 0.5
	var changed := 0x7FFF if full else buttons ^ _buttons
	for i in 15:
		if changed & (1 << i):
			var e := InputEventJoypadButton.new()
			e.device = 0
			e.button_index = i as JoyButton
			e.pressed = (buttons & (1 << i)) != 0
			Input.parse_input_event(e)
	_buttons = buttons
	for i in 6:
		if full or absf(axes[i] - _axes[i]) > 0.001:
			var m := InputEventJoypadMotion.new()
			m.device = 0
			m.axis = i as JoyAxis
			m.axis_value = axes[i]
			Input.parse_input_event(m)
			_axes[i] = axes[i]
