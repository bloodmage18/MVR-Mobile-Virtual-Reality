@tool
extends Area3D
## A floating island: grass on top, a rock cone hanging below, a few trees, maybe a waterfall over the edge.
## The node is at the middle of the grass top. Flying into it costs a hull point. The editor shows it.

@export var radius := 8.0:
	set(v):
		radius = maxf(v, 1.0)
		_rebuild()
@export var depth := 14.0:                 ## how far the rock hangs below the top
	set(v):
		depth = maxf(v, 1.0)
		_rebuild()
@export var trees := 4:
	set(v):
		trees = v
		_rebuild()
@export var waterfall := false:
	set(v):
		waterfall = v
		_rebuild()
@export var noise_seed := 1:
	set(v):
		noise_seed = v
		_rebuild()
@export var grass := Color(0.36, 0.62, 0.3):
	set(v):
		grass = v
		_rebuild()
@export var rock := Color(0.5, 0.42, 0.36):
	set(v):
		rock = v
		_rebuild()

var _built: Node3D


func _ready() -> void:
	_rebuild()
	if Engine.is_editor_hint():
		return
	add_to_group("obstacle")
	collision_layer = 2
	collision_mask = 0
	monitoring = false
	var top := CollisionShape3D.new()                          # the wide top part
	var cyl := CylinderShape3D.new()
	cyl.radius = radius * 0.95
	cyl.height = depth * 0.45
	top.shape = cyl
	top.position.y = -depth * 0.2
	add_child(top)
	var low := CollisionShape3D.new()                          # the narrow hanging part
	var cyl2 := CylinderShape3D.new()
	cyl2.radius = radius * 0.45
	cyl2.height = depth * 0.55
	low.shape = cyl2
	low.position.y = -depth * 0.68
	add_child(low)


func _rebuild() -> void:
	if not is_inside_tree():
		return
	if _built:
		_built.queue_free()
	_built = Node3D.new()
	add_child(_built)
	var rng := RandomNumberGenerator.new()
	rng.seed = noise_seed
	var top := CylinderMesh.new()
	top.top_radius = radius
	top.bottom_radius = radius * 0.92
	top.height = 1.4
	top.radial_segments = 14
	top.rings = 1
	_add_mesh(top, Vector3(0, -0.7, 0), grass)
	var cone := CylinderMesh.new()
	cone.top_radius = radius * 0.92
	cone.bottom_radius = radius * 0.08
	cone.height = depth - 1.4
	cone.radial_segments = 9
	cone.rings = 2
	_add_mesh(cone, Vector3(0, -1.4 - (depth - 1.4) * 0.5, 0), rock)
	var tree := CylinderMesh.new()                             # a cone tree
	tree.top_radius = 0.0
	tree.bottom_radius = 1.0
	tree.height = 1.0
	tree.radial_segments = 7
	tree.rings = 1
	for i in trees:
		var a := rng.randf() * TAU
		var d := sqrt(rng.randf()) * radius * 0.75
		var h := rng.randf_range(2.5, 5.0)
		var mi := _add_mesh(tree, Vector3(cos(a) * d, h * 0.5, sin(a) * d), Color(0.18, 0.42, 0.22))
		mi.scale = Vector3(h * 0.35, h, h * 0.35)
	if waterfall:
		var fall := BoxMesh.new()
		fall.size = Vector3(2.2, depth * 2.2, 0.4)
		var a := rng.randf() * TAU
		var mi := _add_mesh(fall, Vector3(cos(a) * radius * 0.98, -depth * 1.1, sin(a) * radius * 0.98), Color(0.7, 0.85, 1.0, 0.65))
		mi.rotation.y = -a + PI / 2
		var m := mi.material_override as StandardMaterial3D
		m.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
		m.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED


func _add_mesh(mesh: Mesh, pos: Vector3, c: Color) -> MeshInstance3D:
	var mi := MeshInstance3D.new()
	mi.mesh = mesh
	mi.position = pos
	var m := StandardMaterial3D.new()
	m.albedo_color = c
	m.roughness = 1.0
	mi.material_override = m
	_built.add_child(mi)
	return mi
