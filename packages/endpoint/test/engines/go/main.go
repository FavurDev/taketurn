// Hop: spikes roll in from the right. Jump over eight of them. It has no window, only its numbers.
//
// There is no copy of the endpoint file here. overlay.json tells Go to read packages/endpoint/go/taketurn.go as if it
// were taketurn/taketurn.go in this folder. Its paths count from the folder that the command runs in, so run it here:
//
//	go vet -overlay overlay.json ./...
//	go build -overlay overlay.json -o build/ .
package main

import (
	"fmt"
	"math"
	"os"
	"slices"
	"time"

	"hop/taketurn"
)

const (
	ground = 420.0
	toWin  = 8
	step   = 1.0 / 60
)

type game struct {
	x, z, up float64
	spikes   []float64
	gaps     []float64
	next     float64
	sent     int
	passed   int
	time     float64
	over     bool
	won      bool
	tripped  bool
}

var agent taketurn.Agent

func newGame(seed int) *game {
	g := &game{x: 200, z: ground, next: 1}
	dice := uint64(seed)
	for range toWin {
		g.gaps = append(g.gaps, 0.9+float64(roll(&dice)%701)/1000)
	}
	return g
}

// roll is the next number of a seeded row (splitmix64).
func roll(dice *uint64) uint64 {
	*dice += 0x9e3779b97f4a7c15
	z := *dice
	z = (z ^ z>>30) * 0xbf58476d1ce4e5b9
	z = (z ^ z>>27) * 0x94d049bb133111eb
	return z ^ z>>31
}

// update is one frame, as Update is in Ebitengine.
func (g *game) update() {
	defer agent.Caught()
	agent.Frame()
	if title := agent.Title("Hop"); title != "" {
		fmt.Println("title:", title)
	}
	if g.over {
		return
	}
	if g.tripped {
		fmt.Println(g.spikes[99])
	}
	g.time += step
	g.x = min(600, max(40, g.x+(agent.Axis("move", "x")+own)*260*step))
	if g.z >= ground && agent.Down("jump") {
		g.up = 640
	}
	g.up -= 1700 * step
	g.z = min(ground, g.z-g.up*step)
	if g.next -= step; g.next <= 0 {
		g.next = g.gaps[g.sent%toWin]
		g.sent++
		g.spikes = append(g.spikes, 1000)
	}
	hit := false
	for i := range g.spikes {
		g.spikes[i] -= 380 * step
		hit = hit || g.z > ground-40 && math.Abs(g.spikes[i]-g.x) < 30
	}
	if len(g.spikes) > 0 && g.spikes[0] < -20 {
		g.spikes = g.spikes[1:]
		g.passed++
	}
	g.won = !hit && g.passed >= toWin
	g.over = hit || g.won
}

var own float64 // the walk, when the game takes "move" itself

func main() {
	g := newGame(1)
	move := taketurn.Stick("Walk", "x")
	if slices.Contains(os.Args, "own-move") {
		move.Run = func(asked taketurn.Args) error { own = asked.Float("x"); return nil }
	}
	agent.Start(taketurn.Game{
		Name: "Hop", Version: "1.0.0",
		State: func() any { return look(g) },
		Reset: func(seed int) error { *g = *newGame(seed); return nil },
		About: map[string]string{
			"player": "z is the height on screen. 420 is the ground",
			"spike":  "How far away the next spike is. null when there is none",
			"passed": "Spikes behind you. Eight win",
		},
		Actions: map[string]taketurn.Tool{
			"move": move,
			"jump": taketurn.Button("Jump, from the ground", 0.1),
			"trip": {About: "A mistake, for the test", Run: func(taketurn.Args) error { g.tripped = true; return nil }},
		},
	})
	for next := time.Now(); ; time.Sleep(time.Until(next)) {
		g.update()
		next = next.Add(time.Second / 60)
	}
}

// --- What TakeTurn may see ---

type place struct {
	X float64 `json:"x"`
	Z float64 `json:"z"`
}

type state struct {
	Player   place     `json:"player"`
	Spike    float64   `json:"spike"` // infinitely far away when there is none, which TakeTurn reads as null
	Passed   int       `json:"passed"`
	Gaps     []float64 `json:"gaps"`
	Time     float64   `json:"time"`
	Over     bool      `json:"over"`
	Won      bool      `json:"won"`
	KilledBy *string   `json:"killedBy"`
}

func look(g *game) state {
	now := state{Player: place{g.x, g.z}, Spike: math.Inf(1), Passed: g.passed, Gaps: g.gaps, Time: g.time, Over: g.over, Won: g.won}
	for _, spike := range g.spikes {
		if away := spike - g.x; away > -40 {
			now.Spike = min(now.Spike, away)
		}
	}
	if g.over && !g.won {
		killer := "spike"
		now.KilledBy = &killer
	}
	return now
}
