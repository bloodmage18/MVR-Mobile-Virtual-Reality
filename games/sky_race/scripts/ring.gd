@tool
extends Area3D
## A ring to fly through: points and a bit of boost. Flying past it costs nothing.

@export var points := 100
@export var boost_gain := 0.25

var _done := false

@onready var mesh: MeshInstance3D = $Mesh


func _ready() -> void:
	if Engine.is_editor_hint():
		return
	add_to_group("gate")
	if mesh.material_override:
		mesh.material_override = mesh.material_override.duplicate()   # each ring turns green on its own


## Returns false if it was already collected.
func collect() -> bool:
	if _done:
		return false
	_done = true
	var m := mesh.material_override as StandardMaterial3D
	if m:
		m.albedo_color = Color(0.45, 1.0, 0.5)
	var tw := create_tween()
	tw.tween_property(mesh, "scale", Vector3.ONE * 1.35, 0.25)
	tw.parallel().tween_property(mesh, "transparency", 1.0, 0.35)
	return true
