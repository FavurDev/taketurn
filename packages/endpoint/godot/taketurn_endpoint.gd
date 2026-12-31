# TakeTurn endpoint 1.0.0 for Godot 4. MIT license. Does nothing unless the game is started with ?taketurn=1.
extends Node
## Lets TakeTurn (https://github.com/FavurDev/taketurn) read your running game and act in it.
##
## Write a script beside this file that extends it, and fill in the values below in its _init. Then, in your main scene:
##
##     func _ready():
##         if OS.is_debug_build() and ResourceLoader.exists("res://taketurn/game.gd"):
##             load("res://taketurn/game.gd").new().join(self)
##
## It talks to 127.0.0.1 and to no other address, and from then on it only answers what it is asked.

const HOST := "127.0.0.1"
## taketurn-host listens on the first free one of these.
const FIRST_PORT := 47800
const LAST_PORT := 47809
## How long one step of connecting may take (ms).
const WAIT := 5000

var game_name: String = ProjectSettings.get_setting("application/config/name", "My Game")
var version: String = str(ProjectSettings.get_setting("application/config/version", "1.0.0"))
## Answers a Dictionary: what a good player looks at. A Vector2 is told as x and z, a Vector3 as x, y and z.
var state: Callable
## What a value means, in a few words.
var about: Dictionary = {}
## What the player can do: {name: {"about": String, "args": {name: type or JSON schema}, "run": Callable(args)}}.
## stick() and button() make one from your input map. A run that cannot do it answers {"error": "why"}.
var actions: Dictionary = {}
## The same for a tester. Without a "reset" of your own, the scene loads again.
var tools: Dictionary = {}

var _all: Dictionary = {}
var _held: Dictionary = {}  # input action: when it comes up (ms), or 0 for "until changed"
var _moved := false  # the action "move" was asked for
var _last: Dictionary = {}
var _crash = null
var _code: String = ""
var _catcher = null


## Was the game started for TakeTurn?
static func wanted() -> bool:
	return "?taketurn=1" in OS.get_cmdline_args() + OS.get_cmdline_user_args() or OS.has_environment("TAKETURN_TTIC_URL")


## Start, next to the scenes, so that a new scene does not take it away. When nobody asked for it, it is gone at once.
func join(from: Node) -> void:
	var root := from.get_tree().root
	if not wanted() or root.has_meta("taketurn"):
		free()
		return
	root.set_meta("taketurn", true)
	name = "TakeTurn"
	root.add_child.call_deferred(self)


## Walking, from the names in your input map. up and down are for a game seen from above.
func stick(left: String, right: String, up: String = "", down: String = "") -> Dictionary:
	var args := {"x": {"type": "number", "default": 0}}
	if up != "":
		args["z"] = {"type": "number", "default": 0}
	return {"about": "Walk. Holds until changed. 0 stops", "args": args, "example": {"x": 1}, "run": func(asked):
		for pair in [[left, -asked["x"]], [right, asked["x"]], [up, -asked.get("z", 0)], [down, asked.get("z", 0)]]:
			if pair[0] != "":
				_hold(pair[0], clampf(pair[1], 0, 1), 0)}


## One press of a name in your input map. seconds: how long it stays down, when a rule does not say.
func button(input: String, what: String, seconds: float = 0.1) -> Dictionary:
	return {"about": what, "args": {"seconds": {"type": "number", "default": seconds, "minimum": 0.02, "maximum": 10}},
		"run": func(asked):
			if not input in _held:  # asked again while it is down: it is the same press
				_hold(input, 1, Time.get_ticks_msec() + int(asked["seconds"] * 1000))}


## Let go of everything that stick() and button() hold.
func let_go() -> void:
	for input in _held:
		Input.action_release(input)
	_held.clear()


## The same, and a "move" of your own is called with its defaults, when it has them all: they mean "stand still".
func _stand_still() -> void:
	let_go()
	var args := {}
	if _moved and scene() != null and _check(_all["move"].get("args", {}), args) == "":
		_all["move"]["run"].call(args)
	_moved = false


## The scene that plays, or null while a new one loads.
func scene() -> Node:
	var now := get_tree().current_scene
	return now if now != null and now.is_node_ready() else null


func _hold(input: String, strength: float, until: int) -> void:
	if strength > 0:
		Input.action_press(input, strength)
		_held[input] = until
	elif input in _held:
		Input.action_release(input)
		_held.erase(input)


func _process(_delta: float) -> void:
	for input in _held.keys():
		if _held[input] > 0 and Time.get_ticks_msec() >= _held[input]:
			_hold(input, 0, 0)


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS  # it answers while the game is paused, too
	_all = _every_tool()
	_catch_errors()
	if OS.has_environment("TAKETURN_TTIC_URL"):  # the TakeTurn library says where to connect in this way
		await _talk({"url": OS.get_environment("TAKETURN_TTIC_URL"), "session": OS.get_environment("TAKETURN_TTIC_SESSION"),
			"token": OS.get_environment("TAKETURN_TTIC_TOKEN")})
		return
	var me := "%x%x" % [OS.get_process_id(), Time.get_ticks_usec()]
	var tries := 1
	while true:
		var found: Dictionary = await _find_host(me, tries)
		var pause := 1.0  # a command waits three seconds for a game that is looking for its host
		match str(found.get("error", "")):
			"replaced":
				return  # a newer window of the game has the connection
			"ambiguous":  # two windows have the same title, so the host asks for a mark in ours
				_mark(" " + str(found["code"]))
				pause = 0.25
		if found.has("url"):
			var how: String = await _talk(found)
			_stand_still()
			if how == "refused":
				return
			pause = 0.25
			if how == "served":
				tries = 1
			elif tries < 3:
				tries += 1
			else:
				pause = 2.0
		await get_tree().create_timer(pause, true, false, true).timeout


# --- Finding the host ---

func _find_host(me: String, tries: int) -> Dictionary:
	var query := HTTPClient.new().query_string_from_dict(
		{"name": game_name, "title": get_window().title, "page": me, "try": tries, "pid": OS.get_process_id()})
	var given := OS.get_environment("TAKETURN_PORT")
	for port in [int(given)] if given != "" else range(FIRST_PORT, LAST_PORT + 1):
		var found: Dictionary = await _get_json(port, "/connect?" + query)
		if found.has("url") or found.has("error"):
			return found
	return {}


## One GET. {} when nobody is there, or when the answer is not a JSON object.
func _get_json(port: int, path: String) -> Dictionary:
	var http := HTTPClient.new()
	if http.connect_to_host(HOST, port) != OK:
		return {}
	var body := PackedByteArray()
	var asked := false
	# Windows takes two seconds to say that a port is closed. An open one answers at once.
	var until := Time.get_ticks_msec() + 100
	while Time.get_ticks_msec() < until:
		http.poll()
		match http.get_status():
			HTTPClient.STATUS_RESOLVING, HTTPClient.STATUS_CONNECTING, HTTPClient.STATUS_REQUESTING:
				pass
			HTTPClient.STATUS_BODY:
				body.append_array(http.read_response_body_chunk())
			HTTPClient.STATUS_CONNECTED when not asked:
				asked = true
				until = Time.get_ticks_msec() + 2 * WAIT
				http.request(HTTPClient.METHOD_GET, path, ["Origin: http://" + HOST])
			_:
				break
		await get_tree().process_frame
	return _parse(body.get_string_from_utf8())


func _mark(code: String) -> void:
	var window := get_window()
	window.title = window.title.trim_suffix(_code) + code
	_code = code


# --- The connection ---

## One connection, from dialing to its end: "served", "failed" or "refused".
func _talk(found: Dictionary) -> String:
	if not RegEx.create_from_string("^ws://127\\.0\\.0\\.1:\\d+(/|$)").search(str(found["url"])):
		return "refused"
	var socket := WebSocketPeer.new()
	socket.outbound_buffer_size = 1 << 20
	if socket.connect_to_url(found["url"]) != OK:
		return "failed"
	var greeted := false
	var registered := false
	var until := Time.get_ticks_msec() + WAIT
	while true:
		socket.poll()
		if socket.get_ready_state() == WebSocketPeer.STATE_CLOSED:
			break
		if socket.get_ready_state() == WebSocketPeer.STATE_OPEN and not greeted:
			greeted = true
			until = Time.get_ticks_msec() + WAIT
			_send(socket, {"id": 1, "method": "taketurn/register", "params": {
				"sessionId": found["session"], "token": found["token"], "protocolVersion": [1],
				"application": {"name": game_name, "version": version, "language": "gdscript"}}})
		while socket.get_available_packet_count() > 0:
			var message := _parse(socket.get_packet().get_string_from_utf8())
			if message.has("method"):
				if message.get("id") != null:
					_send(socket, await _answer(message))
			elif not registered:
				var result = message.get("result")
				registered = result is Dictionary and result.get("status") == "registered"
				if not registered:
					push_warning("TakeTurn: the host refused this game: %s" % message.get("error"))
					socket.close()
					return "refused" if int(message.get("error", {}).get("code", 0)) == -32600 else "failed"
				_mark("")
		if not registered and Time.get_ticks_msec() > until:
			socket.close()
			return "failed"
		await get_tree().process_frame
	return "served" if registered else "failed"


func _send(socket: WebSocketPeer, message: Dictionary) -> void:
	message["jsonrpc"] = "2.0"
	socket.send_text(JSON.stringify(message, "", false))


func _parse(text: String) -> Dictionary:
	var json := JSON.new()
	if json.parse(text) != OK or not json.data is Dictionary:
		return {}
	return json.data


# --- The answers ---

func _every_tool() -> Dictionary:
	for list in [actions, tools]:
		for key in list:
			var args: Dictionary = list[key].get_or_add("args", {})
			for one in args:
				if args[one] is String:
					args[one] = {"type": args[one]}
	if not tools.has("reset"):
		tools["reset"] = {"about": "Load the scene again. The same seed gives the same random numbers",
			"args": {"seed": {"type": "integer", "default": 1}}, "run": _load_again}
	var all := {}
	all.merge(tools)
	all.merge(actions)
	all["reset"] = tools["reset"].merged({"run": _reset}, true)
	all.merge({
		"get_state": {"about": "The game now. describe explains it", "run": func(_args): return _look()},
		"describe": {"about": "What each value and action means", "run": func(_args): return _describe()},
		"set_acts": {"about": "Who presses", "args": {"acts": {"type": "string", "enum": ["driver", "keys", "both"]}},
			"run": func(args): return {"acts": args["acts"]}},
		"taketurn.state": {"about": "get_state, under state", "run": func(_args): return {"state": _look()}},
		"taketurn.readiness": {"about": "Can it take a reset?", "run": func(_args):
			return {"ready": true} if scene() != null else {"ready": false, "detail": "loading"}},
		"taketurn.reset": {"about": "reset, by seed", "args": {"seed": {"type": "integer", "default": 0}},
			"run": func(args):
				var wrong := _check(tools["reset"]["args"], args)
				var answer = {"error": wrong} if wrong != "" else await _reset(args)
				return answer if answer is Dictionary and answer.has("error") else {"reset": true}},
	})
	return all


func _look() -> Dictionary:
	if scene() != null and state.is_valid():
		var now = state.call()
		if now is Dictionary:
			_last = _plain(now)
	return _last.merged({"crash": _crash}, true)


func _reset(args: Dictionary):
	_stand_still()
	var answer = await tools["reset"]["run"].call(args)
	_crash = null
	return answer


func _load_again(args: Dictionary) -> void:
	seed(args["seed"])
	var old := get_tree().current_scene
	get_tree().paused = false
	get_tree().reload_current_scene()
	while scene() == null or scene() == old:
		await get_tree().process_frame


## Godot's own values, as JSON has them.
func _plain(value):
	if value is Dictionary:
		var out := {}
		for key in value:
			out[str(key)] = _plain(value[key])
		return out
	if value is Array:
		return value.map(_plain)
	if value is Vector2 or value is Vector2i:
		return {"x": _plain(value.x), "z": _plain(value.y)}
	if value is Vector3 or value is Vector3i:
		return {"x": _plain(value.x), "y": _plain(value.y), "z": _plain(value.z)}
	if value is float:
		return snappedf(value, 0.0001) if is_finite(value) else null
	return value if value == null or value is bool or value is int or value is String else str(value)


func _describe() -> Dictionary:
	return {"name": game_name, "version": version, "about": about, "actions": _shown(actions), "tools": _shown(tools),
		"profile": ["taketurn.readiness", "taketurn.state", "taketurn.reset"],
		"notes": ["State moves between two reads unless the game is paused or over."]}


## The list without the Callables, which JSON cannot hold.
func _shown(list: Dictionary) -> Dictionary:
	var out := {}
	for key in list:
		out[key] = list[key].duplicate()
		out[key].erase("run")
	return out


func _answer(message: Dictionary) -> Dictionary:
	# Every number in Godot's JSON is a float, and an id must go back as it came.
	var id = message["id"]
	var out := {"id": int(id) if id is float else id}
	var params: Dictionary = message.get("params", {})
	match message["method"]:
		"tools/list":
			out["result"] = {"tools": _all.keys().map(_listed)}
		"resources/list":
			out["result"] = {"resources": []}
		"tools/call":
			var tool = _all.get(params.get("name"))
			var args: Dictionary = params.get("arguments", {})
			if tool == null:
				out["error"] = {"code": -32601, "message": "Tool not found: %s" % params.get("name")}
				return out
			var wrong := _check(tool.get("args", {}), args)
			if wrong != "":
				out["error"] = {"code": -32602, "message": "Invalid params: " + wrong}
				return out
			_moved = _moved or params.get("name") == "move"
			var body = await tool["run"].call(args)
			body = {} if body == null else _plain(body) if body is Dictionary else {"value": _plain(body)}
			var failed: bool = body.has("error")
			out["result"] = {"content": [{"type": "text", "text": str(body["error"]) if failed
				else JSON.stringify(body, "", false)}], "structuredContent": body, "isError": failed}
		_:
			out["error"] = {"code": -32601, "message": "Method not found: %s" % message["method"]}
	return out


func _listed(key: String) -> Dictionary:
	var args: Dictionary = _all[key].get("args", {})
	return {"name": key, "description": _all[key].get("about", ""), "inputSchema": {"type": "object", "properties": args,
		"required": args.keys().filter(func(one): return not args[one].has("default"))}}


## Fills in the defaults. Says what is wrong with the arguments, or "" when they are right.
func _check(schemas: Dictionary, args: Dictionary) -> String:
	for key in schemas:
		var schema: Dictionary = schemas[key]
		if not args.has(key):
			if not schema.has("default"):
				return "missing '%s'" % key
			args[key] = schema["default"]
		var given = args[key]
		var right := true
		match schema.get("type"):
			"number":
				right = given is float or given is int
			"integer":
				right = given is int or given is float and given == floorf(given)
				if right:
					args[key] = int(given)
			"string":
				right = given is String
			"boolean":
				right = given is bool
			"array":
				right = given is Array
			"object":
				right = given is Dictionary
		if not right:
			return "'%s' must be of type %s" % [key, schema["type"]]
		if schema.has("enum") and not args[key] in schema["enum"]:
			return "'%s' must be one of %s" % [key, ", ".join(schema["enum"])]
		if schema.has("minimum") and args[key] < schema["minimum"]:
			return "'%s' must be %s or more" % [key, schema["minimum"]]
		if schema.has("maximum") and args[key] > schema["maximum"]:
			return "'%s' must be %s or less" % [key, schema["maximum"]]
	return ""


# --- A script error in the game ---

## Godot 4.5 and newer can tell us. The script is made here, because older versions cannot even read it.
const CATCHER := "extends Logger
var found: Callable
func _log_error(_function, file, line, code, rationale, _editor, type, _traces):
	if type == ERROR_TYPE_SCRIPT:
		found.call_deferred(rationale if rationale != \"\" else code, file, line)
func _log_message(_message, _error):
	pass
"


func _catch_errors() -> void:
	if not ClassDB.class_exists("Logger"):
		return
	var script := GDScript.new()
	script.source_code = CATCHER
	if script.reload() == OK:
		_catcher = script.new()
		_catcher.found = _crashed
		OS.call("add_logger", _catcher)


func _exit_tree() -> void:
	if _catcher != null:
		OS.call("remove_logger", _catcher)
	let_go()


## The first error wins. Later ones are counted.
func _crashed(message: String, file: String, line: int) -> void:
	if _crash != null:
		_crash["more"] = _crash.get("more", 0) + 1
		return
	_crash = {"message": message, "where": "%s:%d" % [file.get_file(), line], "step": _last.get("step"), "t": _last.get("time")}
