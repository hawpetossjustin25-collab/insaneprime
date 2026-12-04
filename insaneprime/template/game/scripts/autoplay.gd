extends Node

## If true, the script will simulate input actions to move the player.
var enabled: bool = false:
	set(value):
		if enabled != value:
			enabled = value
			if enabled:
				_stuck_ticks = 0
				_stuck_pos = Vector3.ZERO
				_player_cache = null
			else:
				_release_all()

var _target_pos: Vector3 = Vector3.ZERO
var _stuck_pos: Vector3 = Vector3.ZERO
var _stuck_ticks: int = 0
var _rng = RandomNumberGenerator.new()
var _player_cache: CharacterBody3D = null

func _ready():
	_rng.randomize()

func _physics_process(_delta: float) -> void:
	if not enabled:
		return
	
	var player = _get_player()
	if not player:
		return
		
	# Navigate towards points of interest or wander
	if player.global_position.distance_to(_target_pos) < 2.0 or _target_pos == Vector3.ZERO:
		_target_pos = _pick_new_target(player.global_position)
	
	_drive_towards(player, _target_pos)
	
	# Stuck detection: if position hasn't changed much in ~1 second (60 ticks)
	if player.global_position.distance_to(_stuck_pos) < 0.05:
		_stuck_ticks += 1
	else:
		_stuck_pos = player.global_position
		_stuck_ticks = 0
		
	if _stuck_ticks > 60:
		_try_recover()
		_stuck_ticks = 0

func _get_player() -> CharacterBody3D:
	if is_instance_valid(_player_cache):
		return _player_cache
	_player_cache = get_tree().get_first_node_in_group("player") as CharacterBody3D
	return _player_cache

func _pick_new_target(curr: Vector3) -> Vector3:
	var pois = get_tree().get_nodes_in_group("poi")
	if not pois.is_empty():
		return (pois.pick_random() as Node3D).global_position
	
	# Wander within a 20m radius
	return curr + Vector3(_rng.randf_range(-20, 20), 0, _rng.randf_range(-20, 20))

func _drive_towards(player: CharacterBody3D, target: Vector3) -> void:
	var dir = (target - player.global_position).normalized()
	var local_dir = player.global_transform.basis.inverse() * dir
	
	# Look towards target
	if local_dir.x < -0.1:
		Input.action_press("look_left")
		Input.action_release("look_right")
	elif local_dir.x > 0.1:
		Input.action_press("look_right")
		Input.action_release("look_left")
	else:
		Input.action_release("look_left")
		Input.action_release("look_right")
		
	# Move towards target
	if local_dir.z < -0.1:
		Input.action_press("move_forward")
		Input.action_release("move_back")
	elif local_dir.z > 0.1:
		Input.action_press("move_back")
		Input.action_release("move_forward")
	else:
		Input.action_release("move_forward")
		Input.action_release("move_back")

func _try_recover() -> void:
	Input.action_press("jump")
	# Release jump after a short time
	get_tree().create_timer(0.2).timeout.connect(func(): Input.action_release("jump"))
	_target_pos = _pick_new_target(_stuck_pos)

func _release_all() -> void:
	for a in ["move_forward", "move_back", "move_left", "move_right", "look_left", "look_right", "jump"]:
		Input.action_release(a)