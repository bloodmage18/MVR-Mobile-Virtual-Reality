@tool
extends MeshInstance3D
## The ground of a surface section: a flat strip down the middle to fly over, the land rising toward
## the sides. The shape between the two ends changes with the settings below (low plains, a deep canyon,
## rolling hills); at both ends it always has the same edge profile, so any two ground pieces line up.
## The editor shows it; change a value and it rebuilds.

@export var length := 120.0:
	set(v):
		length = v
		_rebuild()
@export var width := 320.0:
	set(v):
		width = v
		_rebuild()
@export var flat_half_width := 20.0:      ## the flat strip in the middle
	set(v):
		flat_half_width = v
		_rebuild()
@export var side_height := 30.0:          ## how high the land rises at the sides, mid-section
	set(v):
		side_height = v
		_rebuild()
@export var bumpiness := 6.0:             ## hills and dips (also on the flat strip, but gentler)
	set(v):
		bumpiness = v
		_rebuild()
@export var noise_seed := 1:
	set(v):
		noise_seed = v
		_rebuild()
@export var color := Color(0.42, 0.38, 0.36):
	set(v):
		color = v
		_rebuild()

const EDGE_SIDE_HEIGHT := 14.0            ## the side height at both ends (shared by every piece)
const FADE := 25.0                        ## metres over which the ends blend to the shared profile


func _ready() -> void:
	_rebuild()


func _rebuild() -> void:
	if not is_inside_tree():
		return
	var noise := FastNoiseLite.new()
	noise.seed = noise_seed
	noise.frequency = 0.02
	var nx := 48
	var nz := 30
	var h := func(x: float, z: float) -> float:
		var to_end := minf(-z, length + z)                       # distance to the nearer end
		var mid := clampf(to_end / FADE, 0.0, 1.0)              # 0 at the ends, 1 in the middle
		mid = mid * mid * (3.0 - 2.0 * mid)
		var side := clampf((absf(x) - flat_half_width) / (width * 0.5 - flat_half_width), 0.0, 1.0)
		side = side * side
		var hs := lerpf(EDGE_SIDE_HEIGHT, side_height, mid)
		var bump := noise.get_noise_2d(x, z) * bumpiness * mid
		var flat_bump := bump * 0.15 if absf(x) < flat_half_width else bump
		return side * hs + flat_bump
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	st.set_smooth_group(-1)                                     # flat-shaded facets
	for iz in nz:
		for ix in nx:
			var x0 := -width * 0.5 + width * ix / nx
			var x1 := -width * 0.5 + width * (ix + 1) / nx
			var z0 := -length * iz / nz
			var z1 := -length * (iz + 1) / nz
			var a := Vector3(x0, h.call(x0, z0), z0)
			var b := Vector3(x1, h.call(x1, z0), z0)
			var c := Vector3(x1, h.call(x1, z1), z1)
			var d := Vector3(x0, h.call(x0, z1), z1)
			for v in [a, c, b, a, d, c]:
				st.add_vertex(v)
	st.generate_normals()
	mesh = st.commit()
	var m := StandardMaterial3D.new()
	m.albedo_color = color
	m.roughness = 1.0
	material_override = m
