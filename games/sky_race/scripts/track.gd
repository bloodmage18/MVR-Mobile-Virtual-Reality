extends Node3D
## The endless course. The jet stays near the origin; sections (scenes in res://sections/) stream toward it
## along +Z and are freed once behind. Section kinds take turns (open clouds, floating islands, a canyon run,
## a storm), a few sections of one kind at a time, never the same kind twice in a row.
## Harder sections (section.gd difficulty) come in as the race goes on.

@export var start_section: PackedScene
@export var cloud_sections: Array[PackedScene] = []
@export var island_sections: Array[PackedScene] = []
@export var canyon_sections: Array[PackedScene] = []
@export var storm_sections: Array[PackedScene] = []
@export var view_distance := 700.0          ## keep sections loaded this far ahead
@export var min_run := 3                    ## sections of one kind in a row
@export var max_run := 5
@export var difficulty_1_at := 2500.0       ## metres flown before difficulty-1 sections can come
@export var difficulty_2_at := 7000.0

var distance := 0.0
var menu_mode := false                      ## true: only the start section (behind the menu)

var _sections: Array[Node3D] = []
var _kind := ""
var _left := 0
var _rng := RandomNumberGenerator.new()
var _difficulty_cache := {}


func reset(menu: bool) -> void:
	menu_mode = menu
	for s in _sections:
		s.queue_free()
	_sections.clear()
	distance = 0.0
	_rng.randomize()
	_kind = "clouds"
	_left = 2
	_add(start_section)
	_fill()


func move(dz: float) -> void:
	distance += dz
	for s in _sections:
		s.position.z += dz
	while not _sections.is_empty() and _sections[0].position.z - _len(_sections[0]) > 40.0:
		_sections.pop_front().queue_free()
	_fill()


## The tightest bound radius of the sections between `behind` metres behind the jet and `ahead` in front.
func radius_ahead(ahead: float, behind := 6.0) -> float:
	var r := 1e9
	for s in _sections:
		var z0 := s.position.z
		if z0 - _len(s) < behind and z0 > -ahead:
			r = minf(r, float(s.get("bound_radius")))
	return r if r < 1e8 else 40.0


## The highest floor (section floor_y) between `behind` metres behind the jet and `ahead` in front.
func floor_ahead(ahead: float, behind := 6.0) -> float:
	var f := -100.0
	for s in _sections:
		var z0 := s.position.z
		if z0 - _len(s) < behind and z0 > -ahead:
			f = maxf(f, float(s.get("floor_y")))
	return f


## The kind of section at depth z (0 = at the jet, negative = ahead).
func kind_at(z: float) -> String:
	for s in _sections:
		if s.position.z >= z and s.position.z - _len(s) <= z:
			return str(s.get("kind"))
	return ""


func _fill() -> void:
	while _end() > -view_distance:
		_add_next()


func _end() -> float:
	if _sections.is_empty():
		return 10.0
	var last := _sections.back() as Node3D
	return last.position.z - _len(last)


func _len(s: Node3D) -> float:
	return float(s.get("length"))


func _add(scene: PackedScene) -> void:
	var s := scene.instantiate() as Node3D
	s.position.z = _end()
	if bool(s.get("spin")):
		s.rotation.z = _rng.randf() * TAU
	add_child(s)
	_sections.append(s)


func _pools() -> Dictionary:
	return {"clouds": cloud_sections, "islands": island_sections, "canyon": canyon_sections, "storm": storm_sections}


func _add_next() -> void:
	if menu_mode:
		_add(start_section)
		return
	var pools := _pools()
	if _left <= 0:
		var kinds: Array = []
		for k in pools:
			if k != _kind and not (pools[k] as Array).is_empty():
				kinds.append(k)
		if not kinds.is_empty():
			_kind = kinds[_rng.randi() % kinds.size()]
		_left = _rng.randi_range(min_run, max_run)
	_left -= 1
	var pool: Array = pools[_kind]
	var level := 0
	if distance + view_distance > difficulty_2_at:
		level = 2
	elif distance + view_distance > difficulty_1_at:
		level = 1
	var allowed: Array = []
	for p in pool:
		if _difficulty_of(p) <= level:
			allowed.append(p)
	if allowed.is_empty():
		allowed = pool
	_add(allowed[_rng.randi() % allowed.size()])


func _difficulty_of(p: PackedScene) -> int:
	if not _difficulty_cache.has(p):
		var n := p.instantiate()
		_difficulty_cache[p] = int(n.get("difficulty"))
		n.free()
	return _difficulty_cache[p]
