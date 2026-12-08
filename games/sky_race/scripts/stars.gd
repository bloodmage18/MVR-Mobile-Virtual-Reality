extends MultiMeshInstance3D
## Stars. moving = true: streaks that rush past (they stretch with speed, for the feeling of speed).
## moving = false: a fixed, far-away star sphere.

@export var moving := true
@export var count := 260
@export var inner_radius := 10.0     ## streaks: empty tube around the flight path
@export var outer_radius := 80.0
@export var depth := 600.0
@export var far_radius := 900.0      ## far stars
@export var star_size := 0.06

var speed := 0.0
var _pos := PackedVector3Array()


func _ready() -> void:
	var mm := MultiMesh.new()
	mm.transform_format = MultiMesh.TRANSFORM_3D
	var m := StandardMaterial3D.new()
	m.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	m.albedo_color = Color(0.85, 0.9, 1.0)
	if moving:
		var box := BoxMesh.new()
		box.size = Vector3(star_size, star_size, 1.0)
		box.material = m
		mm.mesh = box
	else:
		m.billboard_mode = BaseMaterial3D.BILLBOARD_ENABLED
		m.billboard_keep_scale = true
		var quad := QuadMesh.new()
		quad.size = Vector2(4, 4)
		quad.material = m
		mm.mesh = quad
	mm.instance_count = count
	multimesh = mm
	custom_aabb = AABB(Vector3.ONE * -1200.0, Vector3.ONE * 2400.0)
	for i in count:
		if moving:
			var a := randf() * TAU
			var r := sqrt(randf_range(inner_radius * inner_radius, outer_radius * outer_radius))
			_pos.append(Vector3(cos(a) * r, sin(a) * r, randf_range(-depth, 20.0)))
		else:
			var d := Vector3(randfn(0, 1), randfn(0, 1), randfn(0, 1)).normalized()
			mm.set_instance_transform(i, Transform3D(Basis.from_scale(Vector3.ONE * randf_range(0.4, 1.6)), d * far_radius))
	set_process(moving)


func _process(delta: float) -> void:
	var stretch := clampf(speed * 0.05, 0.2, 9.0)
	var b := Basis.from_scale(Vector3(1, 1, stretch))
	for i in count:
		var p := _pos[i]
		p.z += speed * delta
		if p.z > 20.0:
			p.z -= depth + 20.0
		_pos[i] = p
		multimesh.set_instance_transform(i, Transform3D(b, p))
