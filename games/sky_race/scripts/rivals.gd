extends Node3D
## The rival racers. Each has its own place on the course (dist); the jet is at the player's distance.
## A rival behind you speeds up a little and one far ahead eases off (rubber band), so the race stays close.
## Your place = 1 + how many rivals are ahead of you.

@export var rival_scene: PackedScene
@export var count := 5
@export var colors: Array[Color] = [Color(0.9, 0.2, 0.2), Color(0.95, 0.75, 0.15), Color(0.2, 0.75, 0.35),
	Color(0.65, 0.3, 0.9), Color(0.95, 0.45, 0.75)]
@export var band := 0.22                   ## the most a rival speeds up / slows down to stay close

var racers: Array[Area3D] = []
var _rng := RandomNumberGenerator.new()


func reset(menu: bool) -> void:
	for r in racers:
		r.queue_free()
	racers.clear()
	_rng.randomize()
	if menu:
		return
	for i in count:
		var r := rival_scene.instantiate() as Area3D
		r.set("color", colors[i % colors.size()])
		r.set("dist", 18.0 + i * 16.0)                     # you start at the back of the pack
		var lane := Vector2(_rng.randf_range(-25, 25), _rng.randf_range(-5, 10))
		r.set("lane", lane)
		r.set("target", lane)
		r.set("skill", 0.96 + 0.025 * i + _rng.randf_range(-0.01, 0.01))   # the leaders are a bit quicker
		add_child(r)
		racers.append(r)
		_place(r, 0.0)


func update(delta: float, race_speed: float, player_dist: float, bound: float, floor_y: float, player_lane: Vector2) -> void:
	for r in racers:
		var z := -(float(r.get("dist")) - player_dist)
		var lane: Vector2 = r.get("lane")
		if absf(z) < 25.0 and lane.distance_to(player_lane) < 8.0:     # passing you: keep out of your cockpit
			var away := lane - player_lane
			if away.length() < 0.1:
				away = Vector2(1, 0)
			r.set("target", player_lane + away.normalized() * 10.0)
		var gap: float = float(r.get("dist")) - player_dist
		var rubber := clampf(-gap / 500.0, -band, band)
		var sp: float = race_speed * (float(r.get("skill")) + rubber)
		if float(r.get("spin")) > 0.0:
			sp *= 0.55
		r.set("dist", float(r.get("dist")) + sp * delta)
		r.call("steer", delta, bound, floor_y, _rng)
		_place(r, player_dist)


func place(player_dist: float) -> int:
	var n := 1
	for r in racers:
		if float(r.get("dist")) > player_dist:
			n += 1
	return n


func _place(r: Area3D, player_dist: float) -> void:
	var lane: Vector2 = r.get("lane")
	var z := -(float(r.get("dist")) - player_dist)
	r.position = Vector3(lane.x, lane.y, z)
	r.visible = z > -700.0 and z < 120.0
