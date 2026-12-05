@tool
extends Area3D
## A rock pillar standing on the ground (its base is at this node, it rises along +Y).
## Can't be shot; flying into it costs a hull point. Set height and radius here (the editor shows it).

@export var height := 20.0:
	set(v):
		height = maxf(v, 0.5)
		if is_node_ready():
			_apply()
@export var radius := 1.6:
	set(v):
		radius = maxf(v, 0.2)
		if is_node_ready():
			_apply()

@onready var mesh: MeshInstance3D = $Mesh


func _ready() -> void:
	_apply()
	if Engine.is_editor_hint():
		return
	add_to_group("obstacle")
	var shape := CylinderShape3D.new()
	shape.radius = radius
	shape.height = height
	$Shape.shape = shape
	$Shape.position.y = height * 0.5


func _apply() -> void:
	mesh.scale = Vector3(radius, height, radius)
	mesh.position.y = height * 0.5
