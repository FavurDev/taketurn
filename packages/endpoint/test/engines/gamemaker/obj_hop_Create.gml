// Hop in GameMaker: spikes roll in from the right. Jump over eight of them. This is the Create event of obj_hop.
// The shared test has NOT been run on this game: there was no GameMaker on the computer where it was written.
#macro GROUND 420
#macro TO_WIN 8

new_game = function() {
    hop = {x: 200, z: GROUND, up: 0, spikes: [], gaps: [], next: 1, sent: 0, passed: 0, time: 0, over: false, won: false};
    tripped = false;
    for (var _i = 0; _i < TO_WIN; _i++) hop.gaps[_i] = floor(900 + random(700)) / 1000;
};

play = function(_dt) {
    if (hop.over) return;
    if (tripped) {
        tripped = false;
        var _nobody = undefined;
        show_debug_message(_nobody.name);
    }
    hop.time += _dt;
    // The walk comes by the keys that are down and the jump by a new press, so the test sees both.
    var _walk = (keyboard_check(vk_right) ? 1 : 0) - (keyboard_check(vk_left) ? 1 : 0);
    hop.x = clamp(hop.x + _walk * 260 * _dt, 40, 600);
    if (hop.z >= GROUND && keyboard_check_pressed(vk_space)) hop.up = 640;
    hop.up -= 1700 * _dt;
    hop.z = min(hop.z - hop.up * _dt, GROUND);
    hop.next -= _dt;
    if (hop.next <= 0) {
        hop.next = hop.gaps[hop.sent mod TO_WIN];
        hop.sent++;
        array_push(hop.spikes, 1000);
    }
    for (var _i = 0; _i < array_length(hop.spikes); _i++) {
        hop.spikes[_i] -= 380 * _dt;
        if (abs(hop.spikes[_i] - hop.x) < 30 && hop.z > GROUND - 40) hop.over = true;
    }
    if (array_length(hop.spikes) > 0 && hop.spikes[0] < -20) {
        array_shift(hop.spikes);
        hop.passed++;
    }
    if (!hop.over && hop.passed >= TO_WIN) {
        hop.over = true;
        hop.won = true;
    }
};

see = function() {
    var _ahead = undefined;
    for (var _i = 0; _i < array_length(hop.spikes); _i++) {
        if (is_undefined(_ahead) && hop.spikes[_i] > hop.x - 40) _ahead = hop.spikes[_i] - hop.x;
    }
    return {player: {x: hop.x, z: hop.z}, spike: _ahead, passed: hop.passed, gaps: hop.gaps, time: hop.time,
        over: hop.over, won: hop.won, killedBy: (hop.over && !hop.won) ? "spike" : undefined};
};

// Without "dies" among the arguments the game catches its own errors and tells them. With it, an error ends the program.
dies = false;
for (var _i = 1; _i <= parameter_count(); _i++) {
    if (parameter_string(_i) == "dies") dies = true;
}

new_game();
if (string_pos("Hop", window_get_caption()) == 0) window_set_caption("Hop");

// room_restart() makes a new obj_hop, so this event runs again. The second taketurn_connect() does nothing.
taketurn_connect({
    name: "Hop",
    state: function() { return obj_hop.see(); },
    about: {player: "z is the height on screen. 420 is the ground", passed: "Spikes behind you. Eight win",
        spike: "How far away the next spike is. null when there is none"},
    reset: function(_seed) { room_restart(); },
    actions: {
        move: taketurn_stick(vk_left, vk_right),
        jump: taketurn_button(vk_space, "Jump, from the ground"),
        trip: {about: "A mistake, for the test", run: function(_args) { obj_hop.tripped = true; }}
    }
});
