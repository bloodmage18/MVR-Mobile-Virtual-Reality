extends SceneTree
## Dev tool: plays Sky Race for a moment in each place and saves PNGs (flat view, the jet can't break).
##   Godot --path games/sky_race --script res://tools/shots.gd -- <output folder>

var out := "user://"


func _initialize() -> void:
	if OS.get_cmdline_user_args().size() > 0:
		out = OS.get_cmdline_user_args()[0]
	var main: Node = load("res://main.tscn").instantiate()
	root.add_child(main)
	current_scene = main
	await process_frame
	var stereo := main.get_node("HMDStereo")
	stereo.enabled = false
	stereo._apply()
	var ship := main.get_node("Ship")
	var track := main.get_node("Track")
	await _wait(1.5)
	await _shot("1_menu")
	ship.max_hull = 999
	main._start()
	await _wait(1.0)
	await _shot("2_countdown")
	await _wait(3.5)
	await _shot("3_race")
	for pair in [["4_clouds", track.cloud_sections[3], 0.0], ["5_islands", track.island_sections[2], 0.0],
			["6_canyon", track.canyon_sections[2], 0.0], ["7_mesas", track.canyon_sections[3], 0.0],
			["8_storm", track.storm_sections[2], 3.0], ["9_sunset", track.island_sections[1], 4500.0]]:
		_place(track, pair[1])
		track.distance = pair[2] if pair[2] > 100.0 else track.distance
		await _wait(0.9 if pair[2] < 1.0 or pair[2] > 100.0 else pair[2])
		await _shot(pair[0])
		if pair[0] in ["5_islands", "6_canyon"]:                   # look to the side and up: is the view full?
			ship._look = Vector2(65.0, 20.0)
			await _wait(0.1)
			await _shot(pair[0] + "_side")
			ship._look = Vector2.ZERO
	main._set_state(main.State.SETTINGS)
	await _wait(0.3)
	await _shot("10_settings")
	quit()


func _place(track: Node, scene: PackedScene) -> void:
	for s in track._sections:
		s.queue_free()
	track._sections.clear()
	track._add(track.start_section)
	track._sections[0].position.z = 40.0
	track._add(scene)
	track._add(scene)


func _wait(seconds: float) -> void:
	var t := 0.0
	while t < seconds:
		await process_frame
		t += 1.0 / 60.0


func _shot(name: String) -> void:
	await process_frame
	var img := root.get_texture().get_image()
	img.save_png(out.path_join(name + ".png"))
	print("saved ", name)
