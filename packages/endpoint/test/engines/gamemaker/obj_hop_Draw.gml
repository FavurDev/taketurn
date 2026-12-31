// The Draw event of obj_hop.
draw_clear(make_colour_rgb(20, 26, 34));
draw_set_colour(make_colour_rgb(38, 48, 61));
draw_rectangle(0, GROUND + 24, 960, 540, false);
draw_set_colour(hop.over && !hop.won ? make_colour_rgb(255, 122, 69) : make_colour_rgb(125, 249, 163));
draw_circle(hop.x, hop.z, 24, false);
draw_set_colour(make_colour_rgb(255, 122, 69));
for (var _i = 0; _i < array_length(hop.spikes); _i++) {
    var _x = hop.spikes[_i];
    draw_triangle(_x - 20, GROUND + 24, _x, GROUND - 26, _x + 20, GROUND + 24, false);
}
