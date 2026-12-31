// TakeTurn endpoint 1.0.0 for GameMaker. MIT license. Does nothing unless the game is started with ?taketurn=1.
// Written for GameMaker 2024 LTS and newer, on Windows, macOS and Linux. It has not run in the real GameMaker yet.
//
// Lets TakeTurn (https://github.com/FavurDev/taketurn) read your running game and act in it. Three steps in the IDE:
// 1. Make a Script asset, delete what is in it, and paste this whole file.
// 2. Make an object obj_taketurn, tick Persistent, and put it in your first room. Its Create event, with your own names:
//
//     taketurn_connect({
//         name: "My Game",
//         state: function() {
//             if (!instance_exists(obj_player)) return {playing: false};
//             return {playing: true, player: {x: obj_player.x, z: obj_player.y}, coins: global.coins};
//         },
//         about: {player: "z is the height on screen"},
//         reset: function(_seed) { room_goto(rm_game); },
//         actions: {move: taketurn_stick(vk_left, vk_right), jump: taketurn_button(vk_space, "Jump")}
//     });
//
// 3. Give the same object the event Asynchronous > Async - Networking, with this one line:
//
//     taketurn_network();
//
// A built game starts with:  MyGame.exe ?taketurn=1
// The IDE's Run button gives no arguments. The Output window shows what it ran: paste that line in a terminal, and add ?taketurn=1
//     Runner.exe -game "C:\...\MyGame.win" ?taketurn=1
//
// state: what a good player looks at. undefined is told as null. Inside these functions, name your objects, as in obj_player.x.
// reset: a new run. random_set_seed(seed) comes just before it, so the same seed gives the same run, if you do not call
//     randomise() after it. If loading takes long, add  ready: function() { return room == rm_game; }
// An action of your own, or one of the tools: {...} for a tester. args: a type or a JSON schema for each ("default" needs quotes):
//     buy: {about: "Buy a thing", args: {item: "string"}, run: function(_args) { return {gold: shop_buy(_args.item)}; }}
//   When it cannot be done, return {error: "why"}.
// On Windows, taketurn_stick and taketurn_button press keys only while the game's window is in front.
// If your game catches its own errors, call taketurn_crashed(error) in the catch. The others are found without it.
// If your game has its own Networking event, start that with:  if (taketurn_network()) exit;
// If it calls instance_deactivate_all, call instance_activate_object(obj_taketurn) after it.
// It talks to 127.0.0.1 and to no other address, and only answers what it is asked.

// taketurn-host listens on the first free port of these. WAIT: seconds that one step of connecting may take. LONGEST: bytes in
// one message. (No comment may stand behind a macro: it could become a part of it.)
#macro __TT_HOST "127.0.0.1"
#macro __TT_FIRST_PORT 47800
#macro __TT_LAST_PORT 47809
#macro __TT_WAIT 5
#macro __TT_LONGEST 4194304
#macro __TT_CRASH_FILE "taketurn_crash.json"

global.__taketurn = undefined;  // all that this file knows, once taketurn_connect() has started it

// Start and end -----------------------------------------------------------------------------------------------------------

// Was the game started for TakeTurn? A web game uses taketurn-endpoint.js, because a browser has no plain sockets.
function taketurn_wanted() {
    if (os_browser != browser_not_a_browser) return false;
    if (os_type != os_windows && os_type != os_macosx && os_type != os_linux) return false;
    if (environment_get_variable("TAKETURN_TTIC_URL") != "") return true;
    for (var _i = 1; _i <= parameter_count(); _i++) {
        if (parameter_string(_i) == "?taketurn=1") return true;
    }
    return false;
}

// Start, if the game was started for TakeTurn. The top of this file says what to give. A second call does nothing.
function taketurn_connect(_given) {
    if (is_struct(global.__taketurn) || !taketurn_wanted()) return;
    var _tt = {
        spec: _given, name: _given[$ "name"] ?? window_get_caption(), version: _given[$ "version"] ?? GM_version,
        by_name: {}, actions: {}, tools: {},  // by_name: every tool
        held: {}, rest: {}, moved: false, frame: 0,  // rest: the frame from which a key may be pressed again
        last: {}, crash: __tt_last_crash(), handler: undefined,
        phase: "rest", till: 0, line: undefined, found: undefined, pending: undefined,  // pending: a reset that is not done
        owner: id, page: __tt_word(), tries: 1, port: 0, last_port: 0, mark: "", fixed: false, clock: undefined
    };
    global.__taketurn = _tt;
    __tt_every_tool(_tt);
    _tt.handler = exception_unhandled_handler(__tt_unhandled);
    var _url = environment_get_variable("TAKETURN_TTIC_URL");
    if (_url != "") {  // the TakeTurn library says where to connect in this way
        _tt.fixed = true;
        __tt_call(_tt, {url: _url, session: environment_get_variable("TAKETURN_TTIC_SESSION"),
            token: environment_get_variable("TAKETURN_TTIC_TOKEN")});
    }
    if (_tt.phase == "off") return;
    // The global time source goes on while the game's own is paused. It runs once a frame, before every Step event.
    _tt.clock = time_source_create(time_source_global, 1, time_source_units_frames, __tt_frame, [], -1);
    time_source_start(_tt.clock);
}

// For a game that catches its own errors: tell this one. The first one wins, and later ones are counted.
function taketurn_crashed(_error) {
    var _tt = global.__taketurn;
    if (!is_struct(_tt)) return;
    if (is_struct(_tt.crash) && !struct_exists(_tt.crash, "before")) {
        _tt.crash.more = (_tt.crash[$ "more"] ?? 0) + 1;
        return;
    }
    __tt_see(_tt, false);
    _tt.crash = {message: string(_error), where: undefined, step: _tt.last[$ "step"], t: _tt.last[$ "time"]};
    if (!is_struct(_error)) return;  // the game threw a text of its own
    _tt.crash.message = string(_error[$ "message"]);
    var _line = _error[$ "line"], _trace = _error[$ "stacktrace"];
    if (!is_numeric(_line) || _line < 1) {  // the call stack says it too: "gml_Object_obj_player_Step_0 (line 12)"
        var _top = is_array(_trace) && array_length(_trace) > 0 ? string(_trace[0]) : "", _at = string_pos("(line ", _top);
        _line = _at > 0 ? real("0" + string_digits(string_delete(_top, 1, _at))) : 0;
    }
    _tt.crash.where = string(_error[$ "script"]) + ".gml:" + string_format(_line, 0, 0);
}

// An error ends the game. GameMaker gives no more events after this, so nobody can ask us any more. The crash is written down
// instead, and the next run tells it until its first reset.
function __tt_unhandled(_error) {
    var _tt = global.__taketurn;
    taketurn_crashed(_error);
    __tt_let_go(_tt);
    var _file = file_text_open_write(__TT_CRASH_FILE);
    file_text_write_string(_file, __tt_json(_tt.crash));
    file_text_close(_file);
    if (!is_undefined(_tt.handler)) return _tt.handler(_error);  // the game had one of its own
    show_debug_message(is_struct(_error) ? _error[$ "longMessage"] : _error);
    return 1;  // the exit code. GameMaker's own window with the error would wait for a click
}

function __tt_last_crash() {
    if (!file_exists(__TT_CRASH_FILE)) return undefined;
    var _file = file_text_open_read(__TT_CRASH_FILE), _crash = __tt_parse(file_text_read_string(_file));
    file_text_close(_file);
    file_delete(__TT_CRASH_FILE);
    _crash.message = "The run before this one ended with: " + string(_crash[$ "message"]);
    _crash.before = true;
    return _crash;
}

function __tt_stop(_tt) {
    __tt_hang_up(_tt);
    __tt_let_go(_tt);
    _tt.phase = "off";
    _tt.pending = undefined;
    if (!is_undefined(_tt.clock)) time_source_stop(_tt.clock);
}

// Once a frame, before the Step events.
function __tt_frame() {
    var _tt = global.__taketurn;
    _tt.frame++;
    __tt_go_on(_tt);
    __tt_keys(_tt);
}

// The Networking event. Answers true when the event was ours, and false when it is about a socket of the game.
function taketurn_network() {
    var _tt = global.__taketurn;
    if (!is_struct(_tt) || !is_struct(_tt.line)) return false;
    var _line = _tt.line, _type = async_load[? "type"];
    if (async_load[? "id"] != _line.socket && async_load[? "socket"] != _line.socket) return false;
    // Coming back to the first room can make the object a second time. Only one of them may take the data.
    if (!instance_exists(_tt.owner)) _tt.owner = id;
    if (_tt.owner != id) return true;
    if (_type == network_type_non_blocking_connect) {
        if (async_load[? "succeeded"]) _line.open = true;  // a "no" may come late, for a port that we have left. Our clock says no
    } else if (_type == network_type_disconnect) {
        _line.over = true;
    } else if (_type == network_type_data) {
        var _size = async_load[? "size"];
        if (_line.at == _line.size) { _line.at = 0; _line.size = 0; }  // all of it was read
        __tt_room(_line.got, _line.size + _size);
        buffer_copy(async_load[? "buffer"], 0, _size, _line.got, _line.size);
        _line.size += _size;
        _line.quiet = 0;
        if (_line.size - _line.at > 2 * __TT_LONGEST) _line.over = true;
    }
    __tt_go_on(_tt);  // answering here and not in the next frame makes a read twice as fast
    return true;
}

// Keys ----------------------------------------------------------------------------------------------------------------------

// Walking, by the keys of your game. up and down are for a game seen from above: z grows down the screen.
function taketurn_stick(_left, _right, _up = undefined, _down = undefined) {
    var _args = {x: {type: "number", "default": 0}};
    if (!is_undefined(_up)) _args.z = {type: "number", "default": 0};
    return {about: "Walk. Holds until changed. 0 stops. A key has no half speed", args: _args, example: {x: 1},
        run: method({left: _left, right: _right, up: _up, down: _down}, function(_asked) {
            var _x = _asked.x, _z = _asked[$ "z"] ?? 0;
            if ((_x != 0 || _z != 0) && __tt_is_behind()) return __tt_behind();
            __tt_hold(left, _x < 0, infinity);
            __tt_hold(right, _x > 0, infinity);
            if (is_undefined(up)) return undefined;
            __tt_hold(up, _z < 0, infinity);
            __tt_hold(down, _z > 0, infinity);
        })};
}

// One press of a key. seconds: how long it stays down, when a rule does not say.
function taketurn_button(_key, _about, _seconds = 0.1) {
    return {about: _about, args: {seconds: {type: "number", "default": _seconds, minimum: 0.02, maximum: 10}},
        run: method({key: _key}, function(_asked) {
            if (__tt_is_behind()) return __tt_behind();
            __tt_hold(key, true, _asked.seconds);
        })};
}

// The manual warns that on Windows keyboard_key_press() can reach outside the game, so the window in front could get the key.
function __tt_is_behind() { return os_type == os_windows && !window_has_focus(); }
function __tt_behind() { return {error: "The game's window is not in front, so another program would get the key. Click the game first"}; }

// Only says what is wanted. __tt_keys() presses and releases, always at the same place in a frame.
function __tt_hold(_key, _down, _seconds) {
    var _held = global.__taketurn.held, _name = string(_key), _one = _held[$ _name];
    if (is_undefined(_one)) {
        if (_down) _held[$ _name] = {key: _key, seconds: _seconds, till: undefined, since: undefined};
    } else if (!_down) {
        _one.till = 0;
    } else if (is_infinity(_seconds)) {  // a button that is asked again while it is down is the same press, so it changes nothing
        _one.till = infinity;
    }
}

// keyboard_check_pressed() sees a press for one step. So a key stays down for two frames at least, and up for two.
function __tt_keys(_tt) {
    var _names = struct_get_names(_tt.held);
    for (var _i = 0; _i < array_length(_names); _i++) {
        var _name = _names[_i], _one = _tt.held[$ _name];
        if (is_undefined(_one.since)) {
            if (_tt.frame < (_tt.rest[$ _name] ?? 0)) continue;
            keyboard_key_press(_one.key);
            _one.since = _tt.frame;
            _one.till ??= current_time + _one.seconds * 1000;
        } else if (current_time >= _one.till && _tt.frame >= _one.since + 2) {
            keyboard_key_release(_one.key);
            struct_remove(_tt.held, _name);
            _tt.rest[$ _name] = _tt.frame + 2;
        }
    }
}

function __tt_let_go(_tt) {
    if (_tt.moved) {  // for a "move" of the maker's own: its defaults mean "stand still"
        _tt.moved = false;
        var _move = _tt.by_name[$ "move"], _args = {};
        if (is_undefined(__tt_check(_move.args, {}, _args))) __tt_run(_move, _args);
    }
    var _names = struct_get_names(_tt.held);
    for (var _i = 0; _i < array_length(_names); _i++) {
        var _one = _tt.held[$ _names[_i]];
        if (!is_undefined(_one.since)) keyboard_key_release(_one.key);
        _tt.rest[$ _names[_i]] = _tt.frame + 2;
    }
    _tt.held = {};
}

// The tools -----------------------------------------------------------------------------------------------------------------

// Reads the game into last. An error in it is an error of the game.
function __tt_see(_tt, _tell) {
    try {
        var _seen = _tt.spec.state();
        if (is_struct(_seen)) _tt.last = _seen;
    } catch (_error) {
        if (_tell) taketurn_crashed(_error);
    }
}

function __tt_look() {
    var _tt = global.__taketurn, _out = {};
    __tt_see(_tt, true);
    var _names = struct_get_names(_tt.last);
    for (var _i = 0; _i < array_length(_names); _i++) _out[$ _names[_i]] = _tt.last[$ _names[_i]];
    _out.crash = _tt.crash;
    return _out;
}

function __tt_describe() {
    var _tt = global.__taketurn;
    return {name: _tt.name, version: _tt.version, about: _tt.spec[$ "about"] ?? {}, actions: _tt.actions, tools: _tt.tools,
        profile: ["taketurn.readiness", "taketurn.state", "taketurn.reset"],
        notes: ["State moves between two reads unless the game is paused or over."]};
}

function __tt_is_ready() {
    var _spec = global.__taketurn.spec, _ready = true;
    try {
        if (struct_exists(_spec, "ready") && !_spec.ready()) _ready = false;
    } catch (_error) {
        _ready = false;  // it may look at an object that is not there yet
    }
    return _ready;
}

// Puts each tool in by_name, and answers the list to show: without the functions, and every argument as a JSON schema.
function __tt_tidy(_tt, _list) {
    var _shown = {}, _names = struct_get_names(_list);
    for (var _i = 0; _i < array_length(_names); _i++) {
        var _given = _list[$ _names[_i]], _one = {}, _keys = struct_get_names(_given), _args = {}, _asked = _given[$ "args"] ?? {};
        for (var _k = 0; _k < array_length(_keys); _k++) _one[$ _keys[_k]] = _given[$ _keys[_k]];
        _keys = struct_get_names(_asked);
        for (var _k = 0; _k < array_length(_keys); _k++) {
            var _schema = _asked[$ _keys[_k]];
            _args[$ _keys[_k]] = is_string(_schema) ? {type: _schema} : _schema;
        }
        _one.args = _args;
        struct_remove(_one, "run");
        _shown[$ _names[_i]] = _one;
        _tt.by_name[$ _names[_i]] = {about: _given[$ "about"] ?? "", args: _args, run: _given[$ "run"]};
    }
    return _shown;
}

// The two resets have no run: __tt_answer() begins them and __tt_reset() ends them, some frames later.
function __tt_every_tool(_tt) {
    var _tools = _tt.spec[$ "tools"] ?? {};
    _tools.reset = {about: "A new run. The same seed gives the same run", args: {seed: {type: "integer", "default": 1}}};
    _tt.tools = __tt_tidy(_tt, _tools);
    _tt.actions = __tt_tidy(_tt, _tt.spec[$ "actions"] ?? {});
    var _own = {
        get_state: {about: "The game now. describe explains it", run: function(_args) { return __tt_look(); }},
        describe: {about: "What each value and action means", run: function(_args) { return __tt_describe(); }},
        set_acts: {about: "Who presses", args: {acts: {type: "string", "enum": ["driver", "keys", "both"]}},
            run: function(_args) { return {acts: _args.acts}; }}
    };
    _own[$ "taketurn.state"] = {about: "get_state, under state", run: function(_args) { return {state: __tt_look()}; }};
    _own[$ "taketurn.readiness"] = {about: "Can it take a reset?", run: function(_args) { return {ready: __tt_is_ready()}; }};
    _own[$ "taketurn.reset"] = {about: "reset, by seed", args: {seed: {type: "integer", "default": 0}}};
    __tt_tidy(_tt, _own);
}

function __tt_type(_value) {
    if (is_undefined(_value)) return "null";
    if (is_string(_value)) return "string";
    if (is_bool(_value)) return "boolean";  // before is_numeric, which says yes to a boolean
    if (is_numeric(_value)) return "number";
    return is_array(_value) ? "array" : "object";
}

// Puts the arguments with their defaults into _args. Answers what is wrong with them, or undefined.
function __tt_check(_schemas, _given, _args) {
    var _names = struct_get_names(_schemas);
    for (var _i = 0; _i < array_length(_names); _i++) {
        var _name = _names[_i], _schema = _schemas[$ _name], _value = _given[$ _name];
        var _want = _schema[$ "type"], _is = __tt_type(_value), _least = _schema[$ "minimum"], _most = _schema[$ "maximum"];
        if (!struct_exists(_given, _name)) {
            if (!struct_exists(_schema, "default")) return "missing '" + _name + "'";
            _value = _schema[$ "default"];
        } else if (!is_undefined(_want) && _is != _want && !(_want == "integer" && _is == "number" && frac(_value) == 0)) {
            return "'" + _name + "' must be of type " + _want;
        } else if (struct_exists(_schema, "enum") && !array_contains(_schema[$ "enum"], _value)) {
            return "'" + _name + "' must be one of " + string_join_ext(", ", _schema[$ "enum"]);
        } else if (_is == "number" && !is_undefined(_least) && _value < _least) {
            return "'" + _name + "' must be " + string(_least) + " or more";
        } else if (_is == "number" && !is_undefined(_most) && _value > _most) {
            return "'" + _name + "' must be " + string(_most) + " or less";
        }
        _args[$ _name] = _value;
    }
    return undefined;
}

// Answers a struct, also when the tool answers something else, or fails.
function __tt_run(_tool, _args) {
    var _body = undefined;
    try {
        _body = _tool.run(_args);
    } catch (_error) {
        _body = {error: is_struct(_error) ? string(_error[$ "message"]) : string(_error)};
        show_debug_message("TakeTurn: " + _body.error);
    }
    if (is_undefined(_body)) return {};
    return is_struct(_body) ? _body : {value: _body};
}

function __tt_listed(_tt) {
    var _out = [], _names = struct_get_names(_tt.by_name);
    for (var _i = 0; _i < array_length(_names); _i++) {
        var _one = _tt.by_name[$ _names[_i]], _args = struct_get_names(_one.args), _required = [];
        for (var _k = 0; _k < array_length(_args); _k++) {
            if (!struct_exists(_one.args[$ _args[_k]], "default")) array_push(_required, _args[_k]);
        }
        array_push(_out, {name: _names[_i], description: _one.about,
            inputSchema: {type: "object", properties: _one.args, required: _required}});
    }
    return _out;
}

function __tt_reply(_tt, _id, _key, _value) {
    var _reply = {jsonrpc: "2.0"};
    _reply[$ "id"] = _id;
    _reply[$ _key] = _value;
    __tt_send(_tt.line, __tt_json(_reply), true);
}

function __tt_reply_body(_tt, _id, _body) {
    var _failed = struct_exists(_body, "error") ? true : false;
    __tt_reply(_tt, _id, "result", {content: [{type: "text", text: _failed ? string(_body.error) : __tt_json(_body)}],
        structuredContent: _body, isError: _failed});
}

function __tt_answer(_tt, _message) {
    var _id = _message[$ "id"], _method = _message[$ "method"], _params = _message[$ "params"];
    if (!is_struct(_params)) _params = {};
    if (_method == "tools/list") return __tt_reply(_tt, _id, "result", {tools: __tt_listed(_tt)});
    if (_method == "resources/list") return __tt_reply(_tt, _id, "result", {resources: []});
    if (_method != "tools/call") return __tt_reply(_tt, _id, "error", {code: -32601, message: "Method not found: " + _method});
    var _name = string(_params[$ "name"]), _tool = _tt.by_name[$ _name], _given = _params[$ "arguments"], _args = {};
    if (is_undefined(_tool)) return __tt_reply(_tt, _id, "error", {code: -32601, message: "Tool not found: " + _name});
    var _wrong = __tt_check(_tool.args, is_struct(_given) ? _given : {}, _args);
    if (!is_undefined(_wrong)) return __tt_reply(_tt, _id, "error", {code: -32602, message: "Invalid params: " + _wrong});
    if (_name == "reset" || _name == "taketurn.reset") {
        __tt_let_go(_tt);
        _tt.pending = {to: _id, brief: _name != "reset", seed: _args.seed, frame: _tt.frame, begun: false, body: {}, till: 0};
        return;
    }
    if (_name == "move") _tt.moved = true;
    __tt_reply_body(_tt, _id, __tt_run(_tool, _args));
}

// A reset takes some frames. The game first sees the released keys, and not in its new run. Then its reset is called. A
// room_goto() or room_restart() in it is done when that event ends, so two frames later the new room has run its Create events.
function __tt_reset(_tt) {
    var _this = _tt.pending;
    if (_tt.frame < _this.frame + 2) return;
    if (!_this.begun) {
        _this.begun = true;
        _this.frame = _tt.frame;
        _this.till = current_time + 10000;
        if (!struct_exists(_tt.spec, "reset")) {
            _this.body = {error: "no reset yet: give taketurn_connect() a reset: function(_seed) { ... }"};
        } else {
            random_set_seed(_this.seed);
            _this.body = __tt_run({run: _tt.spec.reset}, _this.seed);
        }
        if (!struct_exists(_this.body, "error")) return;
    } else if (!__tt_is_ready()) {
        if (current_time < _this.till) return;
        _this.body = {error: "the game was not ready 10 seconds after its reset"};
    }
    _tt.pending = undefined;
    if (!struct_exists(_this.body, "error")) {
        _tt.crash = undefined;
        if (_this.brief) _this.body = {reset: true};
    }
    __tt_reply_body(_tt, _this.to, _this.body);
}

// JSON ----------------------------------------------------------------------------------------------------------------------

// Not json_stringify() for all of it: that may write 7 as 7.0, and it writes NaN as a text. inside: what is around this value,
// so that a circle has an end.
function __tt_json(_value, _inside = []) {
    if (is_undefined(_value) || is_method(_value) || is_ptr(_value)) return "null";
    if (is_bool(_value)) return _value ? "true" : "false";
    if (is_int32(_value) || is_int64(_value)) return string(_value);
    if (is_real(_value)) {
        if (is_nan(_value) || is_infinity(_value)) return "null";
        return string_format(_value, 0, frac(_value) == 0 ? 0 : 4);
    }
    if (!is_array(_value) && !is_struct(_value)) {  // a text, or the name of an instance or an asset
        var _quoted = json_stringify([string(_value)]);
        return string_copy(_quoted, 2, string_length(_quoted) - 2);  // without its [ and ]
    }
    if (array_contains(_inside, _value)) return "null";
    array_push(_inside, _value);
    var _parts = [], _names = is_array(_value) ? undefined : struct_get_names(_value);
    for (var _i = 0; _i < array_length(_names ?? _value); _i++) {
        if (is_undefined(_names)) array_push(_parts, __tt_json(_value[_i], _inside));
        else if (!is_method(_value[$ _names[_i]])) {
            array_push(_parts, __tt_json(_names[_i]) + ":" + __tt_json(_value[$ _names[_i]], _inside));
        }
    }
    array_pop(_inside);
    var _whole = string_join_ext(",", _parts);
    return is_undefined(_names) ? "[" + _whole + "]" : "{" + _whole + "}";
}

// A struct, and an empty one when the text is not a JSON object. true: a text such as "ref room 1" stays a text.
function __tt_parse(_text) {
    var _value = undefined;
    try { _value = json_parse(_text, undefined, true); } catch (_error) { _value = undefined; }
    return is_struct(_value) ? _value : {};
}

// The wire ------------------------------------------------------------------------------------------------------------------
// GameMaker's own network_socket_ws is not used: its manual does not say that an address may have a path, or how to see its end.
// A line is one connection. got: the bytes that came, read up to at. out: the bytes that wait to go. part: a message in parts.

function __tt_dial(_tt, _port, _seconds, _phase) {
    _tt.line = {socket: network_create_socket(network_socket_tcp), open: false, over: false, head: undefined,
        got: buffer_create(4096, buffer_grow, 1), at: 0, size: 0, out: buffer_create(4096, buffer_grow, 1), waiting: 0,
        part: buffer_create(4096, buffer_grow, 1), part_size: 0, quiet: 0, ping: 0};
    _tt.phase = _phase;
    _tt.till = current_time + _seconds * 1000;
    network_connect_raw_async(_tt.line.socket, __TT_HOST, _port);
}

function __tt_hang_up(_tt) {
    var _line = _tt.line;
    if (!is_struct(_line)) return;
    if (_tt.phase == "served" && !_line.over) __tt_write(_line, 8, -1, 0, 0);
    _tt.line = undefined;
    network_destroy(_line.socket);
    buffer_delete(_line.got);
    buffer_delete(_line.out);
    buffer_delete(_line.part);
}

function __tt_room(_buffer, _size) {
    if (buffer_get_size(_buffer) < _size) buffer_resize(_buffer, 2 * _size);
}

// A piece of a buffer as text. The copy is one byte longer, and that byte is the 0 that ends a text.
function __tt_text(_buffer, _from, _size) {
    var _copy = buffer_create(_size + 1, buffer_fixed, 1);
    if (_size > 0) buffer_copy(_buffer, _from, _size, _copy, 0);
    buffer_poke(_copy, _size, buffer_u8, 0);
    var _text = buffer_read(_copy, buffer_string);
    buffer_delete(_copy);
    return _text;
}

function __tt_bytes(_text) {
    var _bytes = buffer_create(string_byte_length(_text) + 1, buffer_fixed, 1);
    buffer_write(_bytes, buffer_text, _text);
    buffer_seek(_bytes, buffer_seek_start, 0);
    return _bytes;
}

// Sends what can go now. What is left goes in a later frame.
function __tt_flush(_line) {
    if (_line.over || _line.waiting == 0) return;
    var _sent = network_send_raw(_line.socket, _line.out, _line.waiting), _left = _line.waiting - max(_sent, 0);
    if (_sent < 0) _line.over = true;
    if (_sent > 0 && _left > 0) {
        var _copy = buffer_create(_left, buffer_fixed, 1);  // a buffer cannot be copied to itself
        buffer_copy(_line.out, _sent, _left, _copy, 0);
        buffer_copy(_copy, 0, _left, _line.out, 0);
        buffer_delete(_copy);
    }
    _line.waiting = max(_left, 0);
}

// One WebSocket frame. kind: 1 text, 8 the end, 9 a ping, 10 the answer to one. A client must hide its bytes with a mask. The mask
// comes from the clock and not from random(): that would change the game's own luck.
function __tt_write(_line, _kind, _data, _from, _size) {
    var _head = _size < 126 ? 6 : (_size < 65536 ? 8 : 14), _at = _line.waiting, _out = _line.out;
    var _mask = (get_timer() * 40503) & $FFFFFFFF;
    __tt_room(_out, _at + _head + _size + 4);
    buffer_poke(_out, _at, buffer_u8, 128 + _kind);
    buffer_poke(_out, _at + 1, buffer_u8, 128 + (_head == 6 ? _size : (_head == 8 ? 126 : 127)));
    var _rest = _size;
    for (var _i = _head - 5; _i > 1; _i--) {  // a long one has its size in the bytes after, the highest first
        buffer_poke(_out, _at + _i, buffer_u8, _rest & 255);
        _rest = _rest >> 8;
    }
    buffer_poke(_out, _at + _head - 4, buffer_u32, _mask);
    if (_size > 0) buffer_copy(_data, _from, _size, _out, _at + _head);
    for (var _i = _at + _head; _i < _at + _head + _size; _i += 4) {  // four bytes at once. What it does after the end is not sent
        buffer_poke(_out, _i, buffer_u32, buffer_peek(_out, _i, buffer_u32) ^ _mask);
    }
    _line.waiting = _at + _head + _size;
    __tt_flush(_line);
}

// Sends a text: as one WebSocket message, or as it is, which is for the lines of HTTP.
function __tt_send(_line, _text, _as_message) {
    var _bytes = __tt_bytes(_text), _size = string_byte_length(_text);
    if (_as_message) __tt_write(_line, 1, _bytes, 0, _size);
    else {
        __tt_room(_line.out, _line.waiting + _size);
        buffer_copy(_bytes, 0, _size, _line.out, _line.waiting);
        _line.waiting += _size;
        __tt_flush(_line);
    }
    buffer_delete(_bytes);
}

// The lines before the empty one, or undefined while not all of them have come.
function __tt_take_head(_line) {
    for (var _i = _line.at; _i + 4 <= _line.size; _i++) {
        if (buffer_peek(_line.got, _i, buffer_u32) != $0A0D0A0D) continue;  // \r\n\r\n, the lowest byte first
        var _head = __tt_text(_line.got, _line.at, _i - _line.at);
        _line.at = _i + 4;
        return _head;
    }
    return undefined;
}

// The next message, or undefined while not all of one has come.
function __tt_hear(_line) {
    while (!_line.over) {
        var _have = _line.size - _line.at, _skip = 2;
        if (_have < 2) return undefined;
        var _first = buffer_peek(_line.got, _line.at, buffer_u8), _size = buffer_peek(_line.got, _line.at + 1, buffer_u8);
        if (_size > 125) {
            _skip = _size == 126 ? 4 : 10;
            if (_have < _skip) return undefined;
            _size = 0;
            for (var _i = 2; _i < _skip; _i++) _size = _size * 256 + buffer_peek(_line.got, _line.at + _i, buffer_u8);
        }
        if (_size + _line.part_size > __TT_LONGEST) { _line.over = true; return undefined; }
        if (_have < _skip + _size) return undefined;
        var _from = _line.at + _skip, _kind = _first & 15;
        _line.at = _from + _size;
        if (_kind == 8) {
            __tt_write(_line, 8, -1, 0, 0);
            _line.over = true;
        } else if (_kind == 9) {
            __tt_write(_line, 10, _line.got, _from, _size);
        } else if (_kind < 3) {  // a text, or more of it
            __tt_room(_line.part, _line.part_size + _size);
            if (_size > 0) buffer_copy(_line.got, _from, _size, _line.part, _line.part_size);
            _line.part_size += _size;
            if (_first < 128) continue;  // not the last part
            var _text = __tt_text(_line.part, 0, _line.part_size);
            _line.part_size = 0;
            return _text;
        }
    }
    return undefined;
}

// Finding the host and talking to it ----------------------------------------------------------------------------------------

function __tt_word() {  // not from random(), as above. The window's number tells two games apart that start together
    return md5_string_utf8(string(get_timer()) + string_format(date_current_datetime(), 0, 8) + string(window_handle()));
}

function __tt_url_text(_text) {
    var _bytes = __tt_bytes(_text), _out = "", _hex = "0123456789ABCDEF";
    repeat (string_byte_length(_text)) {
        var _one = buffer_read(_bytes, buffer_u8);
        var _plain = _one < 128 && string_pos(chr(_one), "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~") > 0;
        _out += _plain ? chr(_one) : "%" + string_char_at(_hex, _one div 16 + 1) + string_char_at(_hex, _one mod 16 + 1);
    }
    buffer_delete(_bytes);
    return _out;
}

function __tt_mark(_tt, _new) {  // what the host wants at the end of the title
    var _title = window_get_caption();
    if (_tt.mark != "" && string_ends_with(_title, _tt.mark)) {
        _title = string_copy(_title, 1, string_length(_title) - string_length(_tt.mark));
    }
    _tt.mark = _new;
    window_set_caption(_title + _new);
}

function __tt_rest(_tt, _seconds) {
    _tt.phase = "rest";
    _tt.till = current_time + _seconds * 1000;
}

function __tt_next_port(_tt) {
    __tt_hang_up(_tt);
    _tt.port++;
    if (_tt.port > _tt.last_port) __tt_rest(_tt, 1);
    else __tt_dial(_tt, _tt.port, 0.1, "knock");  // Windows takes two seconds to say that a port is closed. An open one answers at once
}

// Dials what the host gave. "ws://127.0.0.1:80@other.host/" is another address: only digits may stand before the slash.
function __tt_call(_tt, _found) {
    var _start = "ws://" + __TT_HOST + ":", _url = string(_found.url), _rest = string_delete(_url, 1, string_length(_start));
    var _slash = string_pos("/", _rest), _port = _slash > 0 ? string_copy(_rest, 1, _slash - 1) : _rest;
    _found.path = _slash > 0 ? string_delete(_rest, 1, _slash - 1) : "/";
    var _odd = string_pos(" ", _rest) + string_pos("\r", _rest) + string_pos("\n", _rest);
    if (!string_starts_with(_url, _start) || _port == "" || string_length(_port) > 5 || string_digits(_port) != _port || _odd > 0) {
        show_debug_message("TakeTurn: that is not an address on this computer");
        return __tt_stop(_tt);
    }
    _found.port = _port;
    _tt.found = _found;
    __tt_dial(_tt, real(_port), __TT_WAIT, "dial");
}

// The end of a connection. how: "served", "failed" or "refused".
function __tt_lost(_tt, _how) {
    __tt_hang_up(_tt);
    _tt.found = undefined;
    _tt.pending = undefined;
    if (_how == "refused" || _tt.fixed) return __tt_stop(_tt);
    __tt_let_go(_tt);
    __tt_rest(_tt, _how == "failed" && _tt.tries == 3 ? 2 : 0.25);
    _tt.tries = _how == "served" ? 1 : min(_tt.tries + 1, 3);
}

// What the host said to GET /connect.
function __tt_told(_tt, _found) {
    if (!is_string(_found[$ "url"]) && !is_string(_found[$ "error"])) return __tt_next_port(_tt);
    __tt_hang_up(_tt);
    if (is_string(_found[$ "url"])) return __tt_call(_tt, _found);
    if (_found.error == "replaced") return __tt_stop(_tt);  // a newer window of the game has the connection
    if (_found.error != "ambiguous") return __tt_rest(_tt, 1);
    __tt_mark(_tt, " " + string(_found[$ "code"]));  // two windows have the same title, so the host asks for a mark in ours
    __tt_rest(_tt, 0.25);
}

function __tt_listen(_tt) {
    while (is_struct(_tt.line) && is_undefined(_tt.pending)) {  // after a reset the next message waits for its end
        var _text = __tt_hear(_tt.line);
        if (is_undefined(_text)) return;
        var _message = __tt_parse(_text), _result = _message[$ "result"], _error = _message[$ "error"];
        if (is_string(_message[$ "method"])) {
            if (!is_undefined(_message[$ "id"])) __tt_answer(_tt, _message);
        } else if (_tt.phase == "greet" && is_struct(_result) && _result[$ "status"] == "registered") {
            _tt.phase = "served";
            _tt.found = undefined;
            __tt_mark(_tt, "");
        } else if (_tt.phase == "greet") {
            show_debug_message("TakeTurn: the host refused this game: " + __tt_json(_error));
            __tt_lost(_tt, is_struct(_error) && _error[$ "code"] == -32600 ? "refused" : "failed");
        }
    }
}

// Does what can be done now, and never waits.
function __tt_go_on(_tt) {
    try {
        __tt_step(_tt);
    } catch (_error) {  // a mistake in this file must not end the game
        show_debug_message("TakeTurn stopped: " + string(is_struct(_error) ? _error[$ "message"] : _error));
        __tt_stop(_tt);
    }
}

function __tt_step(_tt) {
    var _line = _tt.line, _late = current_time > _tt.till;
    if (is_struct(_line)) __tt_flush(_line);
    switch (_tt.phase) {
        case "rest":
            if (!_late) break;
            var _given = string_digits(environment_get_variable("TAKETURN_PORT"));
            _tt.port = (_given != "" ? real(_given) : __TT_FIRST_PORT) - 1;
            _tt.last_port = _given != "" ? real(_given) : __TT_LAST_PORT;
            __tt_next_port(_tt);
            break;
        case "knock":
            if (_line.open) {  // no pid: GameMaker cannot tell it
                __tt_send(_line, "GET /connect?name=" + __tt_url_text(_tt.name) + "&title=" + __tt_url_text(window_get_caption())
                    + "&page=" + _tt.page + "&try=" + string(_tt.tries) + " HTTP/1.1\r\nHost: " + __TT_HOST + ":" + string(_tt.port)
                    + "\r\nOrigin: http://" + __TT_HOST + "\r\nConnection: close\r\n\r\n", false);
                _tt.phase = "ask";
                _tt.till = current_time + 2 * __TT_WAIT * 1000;
            } else if (_late) __tt_next_port(_tt);
            break;
        case "ask":
            _line.head ??= __tt_take_head(_line);
            if (!is_undefined(_line.head)) {
                var _parts = string_split(string_lower(_line.head), "\r\ncontent-length:"), _size = 0;
                if (array_length(_parts) > 1) {
                    _parts = string_split(_parts[1], "\r\n");
                    _size = real("0" + string_digits(_parts[0]));
                }
                if (_line.size - _line.at >= _size) return __tt_told(_tt, __tt_parse(__tt_text(_line.got, _line.at, _size)));
            }
            if (_late || _line.over) __tt_next_port(_tt);
            break;
        case "dial":
            if (_line.open) {
                __tt_send(_line, "GET " + _tt.found.path + " HTTP/1.1\r\nHost: " + __TT_HOST + ":" + _tt.found.port
                    + "\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: "
                    + base64_encode(string_copy(__tt_word(), 1, 16)) + "\r\nSec-WebSocket-Version: 13\r\n\r\n", false);
                _tt.phase = "upgrade";
                _tt.till = current_time + __TT_WAIT * 1000;
            } else if (_late) __tt_lost(_tt, "failed");
            break;
        case "upgrade":
            var _head = __tt_take_head(_line);
            if (!is_undefined(_head) && string_starts_with(_head, "HTTP/1.1 101")) {
                var _hello = {jsonrpc: "2.0", params: {sessionId: _tt.found[$ "session"], token: _tt.found[$ "token"],
                    protocolVersion: [1], application: {name: _tt.name, version: _tt.version, language: "gml"}}};
                _hello[$ "id"] = 1;
                _hello[$ "method"] = "taketurn/register";
                __tt_send(_line, __tt_json(_hello), true);
                _tt.phase = "greet";
                _tt.till = current_time + __TT_WAIT * 1000;
            } else if (_late || _line.over || !is_undefined(_head)) __tt_lost(_tt, "failed");
            break;
        case "greet":
            __tt_listen(_tt);
            if (_tt.phase == "greet" && (_late || _line.over)) __tt_lost(_tt, "failed");
            break;
        case "served":
            if (is_struct(_tt.pending)) __tt_reset(_tt);
            __tt_listen(_tt);
            // The manual says that a client is not told when the server goes. So ask, and hang up when five pings get no answer.
            if (current_time > _line.ping) {
                _line.ping = current_time + 1000;
                _line.quiet++;
                __tt_write(_line, 9, -1, 0, 0);
            }
            if (_tt.phase == "served" && (_line.over || _line.quiet > 5)) __tt_lost(_tt, "served");
            break;
    }
}
