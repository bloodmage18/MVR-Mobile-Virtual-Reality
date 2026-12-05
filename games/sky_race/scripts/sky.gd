extends WorldEnvironment
## The sky: day slowly turns to sunset and back as you fly (cycle_length metres for the whole round),
## and a storm darkens it (game.gd sets storm_target while you are in a storm section), with lightning.

@export var cycle_length := 9000.0
@export var sun_path: NodePath = ^"../Sun"

signal lightning

const DAY := {"top": Color(0.22, 0.47, 0.92), "hor": Color(0.68, 0.82, 0.96), "below": Color(0.88, 0.91, 0.95),
	"fog": Color(0.74, 0.84, 0.96), "sun": Color(1.0, 0.97, 0.9), "sun_e": 1.3, "amb": Color(0.62, 0.7, 0.82)}
const SUNSET := {"top": Color(0.28, 0.24, 0.55), "hor": Color(1.0, 0.56, 0.3), "below": Color(0.95, 0.7, 0.6),
	"fog": Color(0.96, 0.62, 0.45), "sun": Color(1.0, 0.62, 0.35), "sun_e": 1.1, "amb": Color(0.7, 0.55, 0.55)}
const STORM := {"top": Color(0.16, 0.18, 0.23), "hor": Color(0.33, 0.35, 0.4), "below": Color(0.3, 0.32, 0.36),
	"fog": Color(0.28, 0.3, 0.35), "sun": Color(0.7, 0.75, 0.85), "sun_e": 0.35, "amb": Color(0.3, 0.33, 0.4)}

var storm_target := 0.0
var _storm := 0.0
var _flash := 0.0
var _next_flash := 2.0
var _sky_timer := 0.0
var _sun: DirectionalLight3D
var _mat: ProceduralSkyMaterial


func _ready() -> void:
	_sun = get_node_or_null(sun_path) as DirectionalLight3D
	if environment and environment.sky:
		_mat = environment.sky.sky_material as ProceduralSkyMaterial


func update(distance: float, delta: float) -> void:
	_storm = move_toward(_storm, storm_target, delta * 0.4)
	var t := 0.5 - 0.5 * cos(TAU * distance / cycle_length)        # 0 = day, 1 = sunset
	var c := {}
	for k in DAY:
		var a = DAY[k]
		var b = SUNSET[k]
		var s = STORM[k]
		var v = lerp(a, b, t)
		c[k] = lerp(v, s, _storm)
	# lightning
	if _storm > 0.6:
		_next_flash -= delta
		if _next_flash <= 0.0:
			_flash = 1.0
			_next_flash = randf_range(2.0, 6.0)
			lightning.emit()
	_flash = maxf(_flash - delta * 4.0, 0.0)
	var f := _flash * (0.6 + 0.4 * sin(_flash * 40.0))             # a flicker
	if _sun:
		_sun.light_color = c["sun"]
		_sun.light_energy = float(c["sun_e"]) + f * 2.5
	environment.ambient_light_color = (c["amb"] as Color).lerp(Color(0.9, 0.92, 1.0), f * 0.7)
	environment.fog_light_color = (c["fog"] as Color).lerp(Color(0.85, 0.88, 1.0), f * 0.6)
	environment.fog_density = lerpf(0.0022, 0.011, _storm)
	_sky_timer -= delta                                              # the sky itself: a few times a second
	if _mat and (_sky_timer <= 0.0 or f > 0.0):
		_sky_timer = 0.25
		_mat.sky_top_color = (c["top"] as Color).lerp(Color(0.8, 0.82, 0.95), f * 0.5)
		_mat.sky_horizon_color = c["hor"]
		_mat.ground_horizon_color = c["hor"]
		_mat.ground_bottom_color = c["below"]


## 0 = day, 1 = full sunset (for the HUD or anything else that wants it)
func sunset_amount(distance: float) -> float:
	return 0.5 - 0.5 * cos(TAU * distance / cycle_length)
