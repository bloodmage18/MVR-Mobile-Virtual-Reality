extends Node3D
## The player's jet. It only moves up / down / left / right: the course streams toward it.
## You sit in the cockpit ($Head, the phone's head tracking); the cockpit frame stays put around you
## (your view never rolls, also not in a barrel roll: the jet rolls around you).
##
## Steering (settings): 0 = controller (left stick; your head looks around freely),
##                      1 = head (look where you want to fly), 2 = both.
## RT / A = shoot, LT / B = boost, LB / RB = barrel roll left / right (a quick dodge), Start = recenter.
## Laptop test (no phone): right stick / arrow keys look around, WASD fly, Space shoot, Shift boost, Q / E roll,
## R recenter.

signal hit(hull: int)
signal destroyed
signal scored(points: int, sound: String)
signal fired
signal rolled

@export var steer_speed := 28.0          ## m/s sideways at full stick
@export var bound_flatness := 0.5        ## the flying space is a wide oval: this much as tall as it is wide
@export var steer_response := 5.0        ## how quickly the ship follows the stick
@export var max_hull := 3
@export var fire_interval := 0.16
@export var shot_range := 320.0
@export var bolt_speed := 900.0
@export var boost_drain := 0.32          ## per second while boosting (a full meter = 1)
@export var boost_recharge := 0.1
@export var head_deadzone := 6.0         ## degrees you can look around before head steering starts
@export var head_full := 24.0            ## degrees for full head steering
@export var look_speed := 110.0          ## laptop test: degrees per second
@export var roll_time := 0.55            ## a barrel roll takes this long; nothing hits you meanwhile
@export var roll_push := 34.0            ## sideways speed at the middle of a roll (m/s)
@export var roll_cooldown := 1.1

@onready var head: Node3D = $Head
@onready var cockpit: Node3D = $Cockpit
@onready var hitbox: Area3D = $Hitbox
@onready var flash: MeshInstance3D = $Head/Flash

var active := false
var steering := 0
var invert_y := false
var bound_radius := 40.0                 ## half the width of the flying space (game.gd, from the sections)
var floor_y := -100.0                    ## the ground under the ship (game.gd), can't fly lower
var world_speed := 0.0                   ## the track's speed (game.gd), for the shots' timing
var vel := Vector2.ZERO
var hull := 3
var boost := 1.0
var boosting := false

var _invuln := 0.0
var _fire_cd := 0.0
var _side := 1.0
var _look := Vector2.ZERO
var _flash_a := 0.0
var _start_was := false
var _bolt_mesh: BoxMesh
var _bolts: Array = []                   # [bolt, metres to go, target or null]
var _roll_t := 0.0
var _roll_dir := 0.0
var _roll_cd := 0.0
var _roll_was := false


func _ready() -> void:
	hitbox.area_entered.connect(_on_area)
	_bolt_mesh = BoxMesh.new()
	_bolt_mesh.size = Vector3(0.08, 0.08, 5.0)
	var m := StandardMaterial3D.new()
	m.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	m.albedo_color = Color(1.0, 0.4, 0.25)
	_bolt_mesh.material = m
	flash.visible = false


func reset() -> void:
	position = Vector3.ZERO
	vel = Vector2.ZERO
	hull = max_hull
	boost = 1.0
	boosting = false
	_invuln = 0.0
	_roll_t = 0.0
	_roll_cd = 0.0
	cockpit.rotation = Vector3.ZERO
	for b in _bolts:
		b[0].queue_free()
	_bolts.clear()


func recenter() -> void:
	head.set("_needs_recenter", true)
	_look = Vector2.ZERO


func phone_tracking() -> bool:
	return bool(head.get("connected"))


func _process(delta: float) -> void:
	if not phone_tracking():                       # laptop test: look around with the right stick / arrows
		var lx := _dz(Input.get_joy_axis(0, JOY_AXIS_RIGHT_X)) + _key(KEY_RIGHT) - _key(KEY_LEFT)
		var ly := _dz(Input.get_joy_axis(0, JOY_AXIS_RIGHT_Y)) + _key(KEY_DOWN) - _key(KEY_UP)
		_look.x = clampf(_look.x - lx * look_speed * delta, -120.0, 120.0)
		_look.y = clampf(_look.y - ly * look_speed * delta, -80.0, 80.0)
		head.rotation = Vector3(deg_to_rad(_look.y), deg_to_rad(_look.x), 0.0)
	var start := Input.is_joy_button_pressed(0, JOY_BUTTON_START) or Input.is_key_pressed(KEY_R)
	if start and not _start_was:
		recenter()
	_start_was = start

	_flash_a = maxf(_flash_a - delta * 2.0, 0.0)
	flash.visible = _flash_a > 0.0
	if flash.visible:
		(flash.material_override as StandardMaterial3D).albedo_color.a = _flash_a

	for i in range(_bolts.size() - 1, -1, -1):     # shots fly out; the rock breaks when the shot gets there
		var e: Array = _bolts[i]
		var bolt := e[0] as Node3D
		var step := (bolt_speed + world_speed) * delta
		bolt.position.z -= bolt_speed * delta
		e[1] -= step
		if e[1] <= 0.0:
			var target = e[2]
			if target != null and is_instance_valid(target) and target.blast():
				scored.emit(int(target.points), "boom")
			bolt.queue_free()
			_bolts.remove_at(i)


func _physics_process(delta: float) -> void:
	if not active:
		return
	var want := steer_input() * steer_speed
	vel = vel.lerp(want, 1.0 - exp(-steer_response * delta))
	_roll_cd -= delta
	var lb := Input.is_joy_button_pressed(0, JOY_BUTTON_LEFT_SHOULDER) or Input.is_key_pressed(KEY_Q)
	var rb := Input.is_joy_button_pressed(0, JOY_BUTTON_RIGHT_SHOULDER) or Input.is_key_pressed(KEY_E)
	if (lb or rb) and not _roll_was and _roll_t <= 0.0 and _roll_cd <= 0.0:
		_roll_dir = -1.0 if lb else 1.0
		_roll_t = roll_time
		_roll_cd = roll_time + roll_cooldown
		rolled.emit()
	_roll_was = lb or rb
	var roll_angle := 0.0
	var side := 0.0
	if _roll_t > 0.0:
		_roll_t -= delta
		var k := 1.0 - maxf(_roll_t, 0.0) / roll_time          # 0 -> 1 through the roll
		roll_angle = -_roll_dir * TAU * (k * k * (3.0 - 2.0 * k))
		side = _roll_dir * roll_push * sin(PI * k)
	var p := Vector2(position.x, position.y) + (vel + Vector2(side, 0.0)) * delta
	var q := Vector2(p.x, p.y / bound_flatness)     # the edge of the flying space: a wide oval
	if q.length() > bound_radius:
		q = q.normalized() * bound_radius
		p = Vector2(q.x, q.y * bound_flatness)
		var n := Vector2(q.x, q.y / bound_flatness).normalized()
		var outward := vel.dot(n)
		if outward > 0.0:
			vel -= n * outward
	if p.y < floor_y + 1.6:                       # the ground
		p.y = floor_y + 1.6
		vel.y = maxf(vel.y, 0.0)
	position.x = p.x
	position.y = p.y
	cockpit.rotation = Vector3(deg_to_rad(vel.y * 0.15), 0.0, deg_to_rad(-vel.x * 0.2) + roll_angle)   # bank + roll

	boosting = _boost_held() and boost > 0.02
	boost = clampf(boost + (-boost_drain if boosting else boost_recharge) * delta, 0.0, 1.0)
	_invuln = maxf(_invuln - delta, 0.0)

	_fire_cd -= delta
	if _shoot_held() and _fire_cd <= 0.0:
		_fire_cd = fire_interval
		_shoot()


## -1..1 on each axis: x = right, y = up.
func steer_input() -> Vector2:
	var v := Vector2.ZERO
	if steering != 1:
		var s := Vector2(Input.get_joy_axis(0, JOY_AXIS_LEFT_X), Input.get_joy_axis(0, JOY_AXIS_LEFT_Y))
		var l := s.length()
		s = Vector2.ZERO if l < 0.15 else s / l * inverse_lerp(0.15, 1.0, minf(l, 1.0))
		s += Vector2(_key(KEY_D) - _key(KEY_A), _key(KEY_S) - _key(KEY_W))
		s.y = -s.y                                 # stick up = fly up
		if invert_y:
			s.y = -s.y
		v += s
	if steering != 0:
		var f := -head.basis.z                     # where you look, in the ship's frame
		var yaw := rad_to_deg(atan2(-f.x, -f.z))   # + = looking left
		var pitch := rad_to_deg(asin(clampf(f.y, -1.0, 1.0)))
		v += Vector2(_head_curve(-yaw), _head_curve(pitch))
	return v.limit_length(1.0)


func _head_curve(deg: float) -> float:
	var a := absf(deg)
	if a < head_deadzone:
		return 0.0
	return signf(deg) * minf((a - head_deadzone) / (head_full - head_deadzone), 1.0)


func _shoot() -> void:
	_side = -_side
	var from := global_position + Vector3(0.7 * _side, -0.35, -1.2)
	var q := PhysicsRayQueryParameters3D.create(from, from + Vector3(0, 0, -shot_range), 4)
	q.collide_with_areas = true
	q.collide_with_bodies = false
	var r := get_world_3d().direct_space_state.intersect_ray(q)
	var dist := shot_range
	var target = null
	if not r.is_empty():
		dist = from.distance_to(r.position)
		if r.collider and r.collider.has_method("blast"):
			target = r.collider
	var bolt := MeshInstance3D.new()
	bolt.mesh = _bolt_mesh
	get_parent().add_child(bolt)
	bolt.global_position = from + Vector3(0, 0, -2.5)
	_bolts.append([bolt, dist, target])
	fired.emit()


func _on_area(a: Area3D) -> void:
	if not active:
		return
	if a.is_in_group("gate"):
		if a.has_method("collect") and a.collect():
			boost = minf(boost + float(a.get("boost_gain")), 1.0)
			scored.emit(int(a.get("points")), "ring")
		return
	if a.is_in_group("obstacle") and _invuln <= 0.0 and _roll_t <= 0.0:
		if a.has_method("blast"):
			a.blast()
		hull -= 1
		_invuln = 1.2
		_flash_a = 0.55
		if hull <= 0:
			active = false
			boosting = false
			destroyed.emit()
		else:
			hit.emit(hull)


func _shoot_held() -> bool:
	return Input.get_joy_axis(0, JOY_AXIS_TRIGGER_RIGHT) > 0.4 or Input.is_joy_button_pressed(0, JOY_BUTTON_A) \
		or Input.is_key_pressed(KEY_SPACE)


func _boost_held() -> bool:
	return Input.get_joy_axis(0, JOY_AXIS_TRIGGER_LEFT) > 0.4 or Input.is_joy_button_pressed(0, JOY_BUTTON_B) \
		or Input.is_key_pressed(KEY_SHIFT)


func _dz(v: float) -> float:
	return 0.0 if absf(v) < 0.15 else v


func _key(k: Key) -> float:
	return 1.0 if Input.is_key_pressed(k) else 0.0
