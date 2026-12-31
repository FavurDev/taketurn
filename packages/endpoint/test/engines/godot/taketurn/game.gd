extends "taketurn_endpoint.gd"


func _init() -> void:
	about = {"player": "z is the height on screen. 420 is the ground", "spike": "How far away the next spike is. null when there is none",
		"passed": "Spikes behind you. Eight win"}
	state = _see
	actions = {
		"move": stick("left", "right"),
		"jump": button("jump", "Jump, from the ground"),
		"trip": {"about": "A mistake, for the test", "run": func(_args): scene().tripped = true},
	}
	if "own-move" in OS.get_cmdline_args() + OS.get_cmdline_user_args():  # a move that does not come from stick()
		actions["move"] = {"about": "Walk", "args": {"x": {"type": "number", "default": 0}}, "run": _walk}


func _walk(args: Dictionary) -> void:
	for pair in [["left", -args["x"]], ["right", args["x"]]]:
		if pair[1] > 0:
			Input.action_press(pair[0], pair[1])
		else:
			Input.action_release(pair[0])


func _see() -> Dictionary:
	var game := scene()
	var ahead: Array = game.spikes.filter(func(x): return x > game.player.x - 40)
	return {"player": game.player, "spike": null if ahead.is_empty() else ahead[0] - game.player.x, "passed": game.passed, "gaps": game.gaps,
		"time": game.time, "over": game.over, "won": game.won, "killedBy": "spike" if game.over and not game.won else null}
