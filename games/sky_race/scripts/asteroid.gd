@tool
extends Area3D
## A rock. Shoot it for points, or fly around it; flying into it costs a hull point.
## Set its size with radius (the editor shows it). In the game each rock gets a random lumpy shape and spin.

@export var radius := 2.0:
	set(v):
		radius = maxf(v, 0.2)
		if is_node_ready():
			_apply()
@export var points := 50
@export var spin_speed := 0.5   ## radians per second, around a random axis

static var _rocks: Array[Mesh] = []

var _axis := Vector3.UP
var _dead := false

@onready var body: Node3D = $Body
@onready var mesh: MeshInstance3D = $Body/Mesh
@onready var burst: CPUParticles3D = $Burst


func _ready() -> void:
	_apply()
	if Engine.is_editor_hint():
		return
	add_to_group("obstacle")
	if _rocks.is_empty():
		for i in 6:
			_rocks.append(_rock_mesh(i * 7 + 3))
	mesh.mesh = _rocks[randi() % _rocks.size()]
	mesh.scale = Vector3(randf_range(0.8, 1.15), randf_range(0.7, 1.0), randf_range(0.8, 1.15))
	body.rotation = Vector3(randf() * TAU, randf() * TAU, 0.0)
	_axis = Vector3(randf() - 0.5, randf() - 0.5, randf() - 0.5).normalized()
	spin_speed *= randf_range(0.4, 1.4)


func _apply() -> void:
	body.scale = Vector3.ONE * radius
	burst.scale_amount_min = 0.4 * radius
	burst.scale_amount_max = 0.9 * radius


func _process(delta: float) -> void:
	if Engine.is_editor_hint() or _dead:
		return
	body.rotate(_axis, spin_speed * delta)


## Breaks the rock. Returns false if it was already broken.
func blast() -> bool:
	if _dead:
		return false
	_dead = true
	body.visible = false
	set_deferred("monitorable", false)
	set_deferred("collision_layer", 0)
	burst.restart()
	return true


## A lumpy, flat-shaded rock made from a low-poly sphere.
static func _rock_mesh(seed_value: int) -> Mesh:
	var sphere := SphereMesh.new()
	sphere.radial_segments = 10
	sphere.rings = 6
	var arrays := sphere.get_mesh_arrays()
	var verts: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
	var index: PackedInt32Array = arrays[Mesh.ARRAY_INDEX]
	var noise := FastNoiseLite.new()
	noise.seed = seed_value
	noise.frequency = 0.9
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	st.set_smooth_group(-1)        # flat shading: every face its own normal
	for i in index:
		var v := verts[i]
		st.add_vertex(v * (1.0 + 0.38 * noise.get_noise_3dv(v * 1.7)))
	st.generate_normals()
	return st.commit()
