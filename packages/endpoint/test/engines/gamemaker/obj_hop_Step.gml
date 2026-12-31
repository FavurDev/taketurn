// The Step event of obj_hop. delta_time is in microseconds.
var _dt = min(delta_time / 1000000, 0.05);
if (dies) {
    play(_dt);
} else {
    try {
        play(_dt);
    } catch (_error) {
        show_debug_message(_error.message);
        taketurn_crashed(_error);
    }
}
