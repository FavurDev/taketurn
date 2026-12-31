extends Node2D
## Hop: spikes roll in from the right. Jump over eight of them. It knows nothing of TakeTurn but the four lines in _ready.

const GROUND := 420.0
const TO_WIN := 8

var player := Vector2(200, GROUND)
var up := 0.0
var spikes: Array[float] = []
var gaps: Array[float] = []
var next := 1.0
var tripped := false
var time := 0.0
var passed := 0
var sent := 0
var over := false
var won := false


func _ready() -> void:
	for i in TO_WIN:
		gaps.append(snappedf(randf_range(0.9, 1.6), 0.001))
	if OS.is_debug_build() and ResourceLoader.exists("res://taketurn/game.gd"):
		load("res://taketurn/game.gd").new().join(self)


func _physics_process(delta: float) -> void:
	if over:
		return
	if tripped:
		tripped = false
		var nobody = null
		print(nobody.name)
	time += delta
	player.x = clampf(player.x + Input.get_axis("left", "right") * 260 * delta, 40, 600)
	if player.y >= GROUND and Input.is_action_pressed("jump"):
		up = 640
	up -= 1700 * delta
	player.y = minf(player.y - up * delta, GROUND)
	next -= delta
	if next <= 0:
		next = gaps[sent % TO_WIN]
		sent += 1
		spikes.append(1000.0)
	for i in spikes.size():
		spikes[i] -= 380 * delta
	while not spikes.is_empty() and spikes[0] < -20:
		spikes.pop_front()
		passed += 1
	if spikes.any(func(x): return absf(x - player.x) < 30 and player.y > GROUND - 40):
		over = true
	elif passed >= TO_WIN:
		over = true
		won = true
	queue_redraw()


func _draw() -> void:
	draw_rect(Rect2(0, 0, 960, 540), Color("141a22"))
	draw_rect(Rect2(0, GROUND + 24, 960, 120), Color("27303c"))
	draw_circle(player, 24, Color("7df9a3") if not over or won else Color("ff7a45"))
	for x in spikes:
		draw_colored_polygon([Vector2(x - 20, GROUND + 24), Vector2(x, GROUND - 26), Vector2(x + 20, GROUND + 24)], Color("ff7a45"))
