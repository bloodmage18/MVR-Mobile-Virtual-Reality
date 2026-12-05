@tool
extends Area3D
## A solid block (tunnel walls, bars, gates). Can't be shot; flying into it costs a hull point.
## Set its size here (the editor shows it).

@export var size := Vector3(17, 8, 2.5):
	set(v):
		size = v
		if is_node_ready():
			_apply()

@onready var mesh: MeshInstance3D = $Mesh


func _ready() -> void:
	_apply()
	if Engine.is_editor_hint():
		return
	add_to_group("obstacle")
	var shape := BoxShape3D.new()
	shape.size = size
	$Shape.shape = shape


func _apply() -> void:
	mesh.scale = size
