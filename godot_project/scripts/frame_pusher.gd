extends Node
## Direct push: sends every rendered frame straight to the encoder, without Windows window capture.
##
## The game reads back its own frames (async, no GPU stall) and streams them as raw RGBA over local
## TCP to ffmpeg, which the bridge starts with "--video push". An alternative to window capture
## ("--video game"): it adds about one frame of delay, but it does not need a visible window and it
## works even when the NVIDIA driver is half-registered (where capture stalled). See docs/GPU_NVIDIA.md.
##
## Off unless the game is started with the user argument --push (start_hmd_nvidia.bat does this):
##     Godot --path godot_project -- --push [--push-port=9102] [--push-fps=60]
## F5 in the editor and play_game.bat are unaffected.

var active := false
var port := 9102
var fps := 60

var _rd: RenderingDevice
var _thread: Thread
var _mutex := Mutex.new()
var _sem := Semaphore.new()
var _latest := PackedByteArray()   # newest finished frame, waiting for the sender thread
var _quit := false
var _size := Vector2i.ZERO

# stats (reported every 5 s)
var _requested := 0
var _read := 0
var _sent := 0
var _skipped := 0
var _lat_sum := 0.0
var _pending_times: Array[int] = []
var _connected := false
var _stats_t := 0


func _ready() -> void:
	for arg in OS.get_cmdline_user_args():
		if arg == "--push":
			active = true
		elif arg.begins_with("--push-port="):
			port = int(arg.get_slice("=", 1))
		elif arg.begins_with("--push-fps="):
			fps = int(arg.get_slice("=", 1))
	if not active:
		set_process(false)
		return
	_rd = RenderingServer.get_rendering_device()
	if _rd == null:
		push_error("frame_pusher: needs the Mobile or Forward+ renderer (no RenderingDevice in Compatibility)")
		active = false
		set_process(false)
		return
	Engine.max_fps = fps
	process_priority = 1000          # run after everything else has updated this frame
	print("[push] direct push on, GPU: %s, sending to tcp://127.0.0.1:%d at up to %d fps"
		% [RenderingServer.get_video_adapter_name(), port, fps])
	_stats_t = Time.get_ticks_msec()
	_thread = Thread.new()
	_thread.start(_sender_loop)


func _process(_delta: float) -> void:
	var vp_tex := get_viewport().get_texture()
	var tex := RenderingServer.texture_get_rd_texture(vp_tex.get_rid())
	if tex.is_valid():
		_size = Vector2i(vp_tex.get_width(), vp_tex.get_height())
		_pending_times.append(Time.get_ticks_usec())
		_rd.texture_get_data_async(tex, 0, _on_frame)
		_requested += 1
	var now := Time.get_ticks_msec()
	if now - _stats_t >= 5000:
		var dt := (now - _stats_t) / 1000.0
		print("[push] %dx%d  render %.1f fps  readback %.1f/s (%.1f ms)  sent %.1f/s  skipped %d  %s"
			% [_size.x, _size.y, _requested / dt, _read / dt, _lat_sum / max(_read, 1),
			   _sent / dt, _skipped, "connected" if _connected else "waiting for the bridge (start_hmd_nvidia.bat)"])
		_requested = 0; _read = 0; _sent = 0; _skipped = 0; _lat_sum = 0.0
		_stats_t = now


## Main thread, a frame or two after the request: the pixels are on the CPU now.
func _on_frame(data: PackedByteArray) -> void:
	_read += 1
	if not _pending_times.is_empty():
		_lat_sum += (Time.get_ticks_usec() - _pending_times.pop_front()) / 1000.0
	_mutex.lock()
	if not _latest.is_empty():
		_skipped += 1                # sender still busy: keep only the newest frame
	_latest = data
	_mutex.unlock()
	_sem.post()


## Sender thread: (re)connects to ffmpeg and writes whole frames. A new ffmpeg starts each time the
## phone opens the video, so connections come and go; frames are only sent whole.
func _sender_loop() -> void:
	var peer: StreamPeerTCP = null
	while not _quit:
		_sem.wait()
		if _quit:
			break
		_mutex.lock()
		var frame := _latest
		_latest = PackedByteArray()
		_mutex.unlock()
		if frame.is_empty():
			continue
		if peer == null or peer.get_status() != StreamPeerTCP.STATUS_CONNECTED:
			peer = _connect()
			_connected = peer != null
			if peer == null:
				continue             # nobody listening: drop the frame, retry on the next one
		if peer.put_data(frame) != OK:
			peer.disconnect_from_host()
			peer = null
			_connected = false
			continue
		_sent += 1
	if peer:
		peer.disconnect_from_host()


func _connect() -> StreamPeerTCP:
	var p := StreamPeerTCP.new()
	if p.connect_to_host("127.0.0.1", port) != OK:
		return null
	var deadline := Time.get_ticks_msec() + 200
	while Time.get_ticks_msec() < deadline:
		p.poll()
		match p.get_status():
			StreamPeerTCP.STATUS_CONNECTED:
				p.set_no_delay(true)
				print("[push] connected to the encoder")
				return p
			StreamPeerTCP.STATUS_ERROR, StreamPeerTCP.STATUS_NONE:
				break
		OS.delay_msec(5)
	return null


func _exit_tree() -> void:
	if _thread:
		_quit = true
		_sem.post()
		_thread.wait_to_finish()
