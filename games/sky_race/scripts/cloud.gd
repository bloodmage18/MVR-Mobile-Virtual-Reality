@tool
extends Node3D
## A cloud: a bunch of puffs inside a box of `size`, laid out from `noise_seed` (the editor shows it).
## Only to look at: you fly through clouds. A flat wide one makes a sea of clouds.

@export var size := Vector3(20, 8, 14):
	set(v):
		size = v
		_rebuild()
@export var puffs := 10:
	set(v):
		puffs = v
		_rebuild()
@export var noise_seed := 1:
	set(v):
		noise_seed = v
		_rebuild()
@export var color := Color(0.97, 0.98, 1.0):
	set(v):
		color = v
		_rebuild()
@export var flat := false:                 ## puffs squashed flat (a cloud sea)
	set(v):
		flat = v
		_rebuild()

static var _puff: SphereMesh

var _mm: MultiMeshInstance3D


func _ready() -> void:
	_rebuild()


func _rebuild() -> void:
	if not is_inside_tree():
		return
	if _puff == null:
		_puff = SphereMesh.new()
		_puff.radial_segments = 12
		_puff.rings = 6
	if _mm == null:
		_mm = MultiMeshInstance3D.new()
		add_child(_mm)
	var rng := RandomNumberGenerator.new()
	rng.seed = noise_seed
	var mm := MultiMesh.new()
	mm.transform_format = MultiMesh.TRANSFORM_3D
	mm.mesh = _puff
	mm.instance_count = puffs
	for i in puffs:
		var p := Vector3(rng.randf_range(-0.5, 0.5) * size.x, rng.randf_range(-0.5, 0.5) * size.y,
				rng.randf_range(-0.5, 0.5) * size.z)
		var r := rng.randf_range(0.35, 0.6) * minf(size.y if not flat else size.z * 0.4, size.x * 0.6)
		var sc := Vector3(r * rng.randf_range(1.0, 1.5), r * (0.35 if flat else rng.randf_range(0.7, 1.0)), r)
		if not flat:
			p.y *= 1.0 - absf(p.x) / maxf(size.x, 0.01)        # rounder: lower at the sides
		mm.set_instance_transform(i, Transform3D(Basis.from_scale(sc), p))
	_mm.multimesh = mm
	var m := StandardMaterial3D.new()
	m.albedo_color = color
	m.roughness = 1.0
	m.rim_enabled = true                                        # bright edges, softer look
	m.rim = 0.6
	m.rim_tint = 0.2
	_mm.material_override = m
	_mm.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
