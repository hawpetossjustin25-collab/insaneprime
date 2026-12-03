extends Node

var _client: StreamPeerTCP = StreamPeerTCP.new()
var _port: int = 0
var _token: String = ""
var _connected: bool = false
var _byte_buffer: PackedByteArray = PackedByteArray()
var _queue: Array = []
var _processing: bool = false

func _ready():
	process_mode = PROCESS_MODE_ALWAYS
	var args = OS.get_cmdline_user_args()
	for i in range(args.size()):
		if args[i] == "--insaneprime-port" and i + 1 < args.size():
			_port = args[i+1].to_int()
		if args[i] == "--insaneprime-token" and i + 1 < args.size():
			_token = args[i+1]
	
	if _port > 0:
		_client.connect_to_host("127.0.0.1", _port)

func _process(_delta):
	_client.poll()
	var status = _client.get_status()
	if status == StreamPeerTCP.STATUS_CONNECTED:
		if not _connected:
			_connected = true
			_send({"token": _token})
		
		if _client.get_available_bytes() > 0:
			var res = _client.get_data(_client.get_available_bytes())
			if res[0] == OK:
				_byte_buffer.append_array(res[1])
			
			var newline_pos = _byte_buffer.find(10)
			while newline_pos != -1:
				var line_bytes = _byte_buffer.slice(0, newline_pos)
				_byte_buffer = _byte_buffer.slice(newline_pos + 1)
				var line = line_bytes.get_string_from_utf8()
				if line.strip_edges() != "":
					var json = JSON.parse_string(line)
					if json and json is Dictionary:
						_queue.push_back(json)
				newline_pos = _byte_buffer.find(10)
		
		if not _processing and not _queue.is_empty():
			_process_queue()
	elif _connected:
		get_tree().quit()

# One JSON object per line. put_utf8_string would put a 4-byte length in front, which isn't JSON.
func _send(message: Dictionary) -> void:
	_client.put_data((JSON.stringify(message) + "\n").to_utf8_buffer())

func _process_queue():
	_processing = true
	while not _queue.is_empty():
		var cmd_data = _queue.pop_front()
		await _handle_command(cmd_data)
	_processing = false

func _handle_command(data: Dictionary):
	var cmd = data.get("command", "")
	var args = data.get("args", {})
	var seq_id = data.get("id")
	var result = {"ok": false, "id": seq_id}
	
	match cmd:
		"pause":
			get_tree().paused = true
			result.ok = true
		"resume":
			get_tree().paused = false
			result.ok = true
		"where":
			var where = _get_where()
			where.id = seq_id
			result = where
		"screenshot":
			var ss = await _take_screenshot(args.get("path", "user://screenshot.png"))
			ss.id = seq_id
			result = ss
	
	_send(result)

func _get_where() -> Dictionary:
	var player = _find_player(get_tree().root)
	var cam = get_viewport().get_camera_3d()
	var pos = [0.0, 0.0, 0.0]
	var facing = [0.0, 0.0, 1.0]
	if player:
		pos = [player.global_position.x, player.global_position.y, player.global_position.z]
		var f = -player.global_transform.basis.z
		facing = [f.x, f.y, f.z]
	
	var node_under = ""
	if cam:
		var space_state = cam.get_world_3d().direct_space_state
		var center = get_viewport().size / 2
		var from = cam.project_ray_origin(center)
		var to = from + cam.project_ray_normal(center) * 100.0
		var query = PhysicsRayQueryParameters3D.create(from, to)
		var hit = space_state.intersect_ray(query)
		if hit:
			node_under = str(hit.collider.name)
			
	return {
		"ok": true,
		"pos": pos,
		"facing": facing,
		"scene": get_tree().current_scene.scene_file_path if get_tree().current_scene else "",
		"node_under": node_under
	}

func _find_player(node: Node) -> CharacterBody3D:
	if node is CharacterBody3D:
		return node
	for child in node.get_children():
		var p = _find_player(child)
		if p: return p
	return null

func _take_screenshot(path: String) -> Dictionary:
	var dir = path.get_base_dir()
	if not DirAccess.dir_exists_absolute(dir):
		DirAccess.make_dir_recursive_absolute(dir)
	await get_tree().process_frame
	await get_tree().process_frame
	var img = get_viewport().get_texture().get_image()
	var err = img.save_png(path)
	return {"ok": err == OK, "path": path}