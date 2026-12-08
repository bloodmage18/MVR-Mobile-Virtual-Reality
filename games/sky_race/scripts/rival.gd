extends Area3D
## A rival jet. rivals.gd moves it; shoot it and it spins out and drops back for a moment.

@export var points := 150
@export var spin_time := 2.5

var dist := 0.0                  ## how far along the course it is (metres, like track.distance)
var lane := Vector2.ZERO         ## where it flies across the course (x right, y up)
var target := Vector2.ZERO
var skill := 1.0                 ## its speed as a share of the race speed
var spin := 0.0                  ## > 0: spinning out
var color := Color(0.9, 0.2, 0.2)
var _avoid_timer := 0.0
var _lane_vel := Vector2.ZERO


func _ready() -> void:
	collision_layer = 4          # shots hit it; flying into it does nothing
	collision_mask = 0
	monitoring = false
	var body := get_node_or_null("Body/Paint") as MeshInstance3D
	if body:
		var m := StandardMaterial3D.new()
		m.albedo_color = color
		m.metallic = 0.3
		m.roughness = 0.4
		body.material_override = m


## Shot: spins out. Returns false if it is already spinning (no points twice).
func blast() -> bool:
	if spin > 0.0:
		return false
	spin = spin_time
	var smoke := get_node_or_null("Smoke") as CPUParticles3D
	if smoke:
		smoke.restart()
	return true


func steer(delta: float, bound: float, floor_y: float, rng: RandomNumberGenerator) -> void:
	_avoid_timer -= delta
	if _avoid_timer <= 0.0:                    # look ahead for rocks and islands, pick a way around
		_avoid_timer = 0.3
		var space := get_world_3d().direct_space_state
		var q := PhysicsRayQueryParameters3D.create(global_position, global_position + Vector3(0, 0, -60), 2)
		q.collide_with_areas = true
		q.collide_with_bodies = false
		var hit := space.intersect_ray(q)
		if not hit.is_empty():
			var c: Vector3 = (hit.collider as Node3D).global_position
			var away := Vector2(global_position.x - c.x, global_position.y - c.y)
			if away.length() < 0.5:
				away = Vector2(rng.randf_range(-1, 1), rng.randf_range(-1, 1))
			target = lane + away.normalized() * 9.0
		elif lane.distance_to(target) < 1.5:
			target = Vector2(rng.randf_range(-1, 1) * (bound - 4.0), rng.randf_range(-0.6, 1) * (bound * 0.5 - 3.0))
	target.x = clampf(target.x, -(bound - 3.0), bound - 3.0)
	target.y = clampf(target.y, -(bound * 0.5 - 2.0), bound * 0.5 - 2.0)
	target.y = maxf(target.y, floor_y + 3.0)
	var want := (target - lane).limit_length(1.0) * 16.0
	_lane_vel = _lane_vel.lerp(want, 1.0 - exp(-3.0 * delta))
	lane += _lane_vel * delta
	if spin > 0.0:
		spin -= delta
		rotation.z += delta * 14.0
	else:
		rotation.z = lerp_angle(rotation.z, -_lane_vel.x * 0.06, 1.0 - exp(-6.0 * delta))
	rotation.x = _lane_vel.y * 0.03
