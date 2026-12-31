// TakeTurn endpoint 1.0.0 for Go. MIT license. Does nothing unless the game is started with ?taketurn=1.

// Package taketurn lets TakeTurn (https://github.com/FavurDev/taketurn) read your running game and act in it.
// It talks to 127.0.0.1 and to no other address, and from then on it only answers what it is asked.
//
// Put this file in a folder of its own, taketurn/taketurn.go, beside your main.go, and import "<module>/taketurn", with
// the module's name from the first line of your go.mod. There it needs no change, so a newer one can be copied over it,
// and none of its names can meet one of yours. It needs Go 1.23 and no other package. Then, here with Ebitengine:
//
//	var agent taketurn.Agent // it does nothing in a normal run
//
//	// In main, before ebiten.RunGame(game):
//	agent.Start(taketurn.Game{
//		Name: "My Game", Version: "1.0.0",
//		State: func() any { // what a good player looks at. A struct works too
//			return map[string]any{"x": game.x, "time": game.time, "over": game.over}
//		},
//		Reset:   func(seed int) error { *game = *newGame(seed); return nil },
//		About:   map[string]string{"x": "Where the player stands, in px"},
//		Actions: map[string]taketurn.Tool{"move": taketurn.Stick("Walk", "x"), "jump": taketurn.Button("Jump", 0.1)},
//	})
//
//	func (g *Game) Update() error {
//		defer agent.Caught() // tells TakeTurn of a panic, which then goes on. The same line goes first in Draw
//		agent.Frame()
//		if title := agent.Title("My Game"); title != "" {
//			ebiten.SetWindowTitle(title)
//		}
//		jump := ebiten.IsKeyPressed(ebiten.KeySpace) || agent.Down("jump")
//		walk := agent.Axis("move", "x") // -1 to 1. Add your own keys to it
//
// In another loop, the same lines go first in the function that makes one frame. To leave the endpoint out of a release
// build, put the Start inside `if dev {`, where dev is a constant that is false.
package taketurn

import (
	"bufio"
	"encoding/binary"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"maps"
	"math"
	"net"
	"net/url"
	"os"
	"path"
	"reflect"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"sync"
	"time"
)

const wait = 5 * time.Second // for one step of connecting

// NotYet is what Reset returns while the game still loads. It is asked again on the next frame.
var NotYet = errors.New("not yet")

// Game is what TakeTurn may know of your game and do in it. State and Reset must be there.
type Game struct {
	Name, Version string
	State         func() any           // anything that encoding/json can write. NaN and infinity become null
	Reset         func(seed int) error // start again. The same seed gives the same run
	About         map[string]string    // what a value in the state means, in a few words
	Actions       map[string]Tool      // what the player can do
	Tools         map[string]Tool      // the same for a tester
}

// Tool is one action. Its arguments are checked, and the defaults filled in, before Run sees them.
// Without a Run they are held, and the game reads them with Axis and Down.
type Tool struct {
	About  string            `json:"about"`
	Args   map[string]Schema `json:"args"`
	Run    func(Args) error  `json:"-"`
	answer func(Args) (any, error)
}

// Schema is the JSON schema of one argument, such as {"type": "number", "default": 0}.
type Schema map[string]any

// Args are the arguments of one call. Every number is a float64, as JSON has them.
type Args map[string]any

func (a Args) Float(name string) float64 { number, _ := a[name].(float64); return number }
func (a Args) Int(name string) int       { return int(a.Float(name)) }

// Stick is a direction, held until it changes. Its axes are "x", or "x" and "z" for a game seen from above.
func Stick(about string, axes ...string) Tool {
	args := map[string]Schema{}
	for _, axis := range axes {
		args[axis] = Schema{"type": "number", "default": 0}
	}
	return Tool{About: about + ". Holds until changed. 0 stops", Args: args}
}

// Button is one press. seconds: how long it stays down, when a rule does not say.
func Button(about string, seconds float64) Tool {
	return Tool{About: about, Args: map[string]Schema{"seconds": {"type": "number", "default": seconds, "minimum": 0.02, "maximum": 10}}}
}

// Agent is your end of it. Keep one, for as long as the game runs.
type Agent struct {
	game  Game
	tools map[string]Tool // nil while TakeTurn is not wanted
	held  map[string]call // only the game's goroutine touches these two
	moved bool            // the action "move" was asked for

	mu               sync.Mutex // for all that follows. Never locked while the game's own code runs
	asked            *call      // for the next frame. There is one at a time, because the socket answers in order
	busy             bool       // the frame is doing it now
	state            string     // the last frame, as a JSON object that is not empty
	crash            Args
	shown, told      bool // the crash is in an answer, and that answer is sent
	connected, letGo bool
	lastFrame        time.Time
	title, mark      string // the window's title, and what the host wants at its end
}

type call struct {
	name string
	args Args
	done chan error
	end  time.Time // of a press. Zero for "until changed"
}

func (a *Agent) locked(do func()) { a.mu.Lock(); defer a.mu.Unlock(); do() }

// Start looks for TakeTurn, on a goroutine of its own. When nobody asked for it: no goroutine, no socket, no cost.
func (a *Agent) Start(game Game) {
	if a.tools == nil && (slices.Contains(os.Args, "?taketurn=1") || os.Getenv("TAKETURN_TTIC_URL") != "") {
		a.game, a.held, a.state, a.title = game, map[string]call{}, `{"value":null}`, game.Name
		a.learn()
		go a.keepConnected()
	}
}

// Frame does what the agent asked, shares the state, and only then answers, so that the first look after a reset shows
// the new run. Call it once a frame, before the game moves.
func (a *Agent) Frame() {
	if a.tools == nil {
		return
	}
	a.mu.Lock()
	now, asked, letGo := time.Now(), a.asked, a.letGo
	a.lastFrame, a.busy, a.letGo = now, asked != nil, false
	a.mu.Unlock()
	reset := asked != nil && asked.name == "reset"
	if letGo || reset {
		a.standStill()
	}
	var err error
	if asked != nil {
		err = a.do(*asked, now)
	}
	maps.DeleteFunc(a.held, func(_ string, one call) bool { return !one.end.IsZero() && now.After(one.end) })
	state := a.look()
	a.mu.Lock()
	defer a.mu.Unlock()
	a.state, a.busy = state, false
	if reset && err == nil {
		a.crash, a.shown, a.told = nil, false, false
	}
	if asked != nil && err != NotYet {
		a.asked = nil
		asked.done <- err
	}
}

// standStill lets go of all that is held. A "move" with a Run of its own is called with its defaults, when it has them all.
func (a *Agent) standStill() {
	clear(a.held)
	still, move := Args{}, a.tools["move"]
	if a.moved && move.Run != nil && check(move.Args, still) == nil {
		_ = move.Run(still)
	}
	a.moved = false
}

func (a *Agent) do(asked call, now time.Time) error {
	a.moved = a.moved || asked.name == "move"
	if run := a.tools[asked.name].Run; run != nil {
		return run(asked.args)
	}
	if seconds := asked.args.Float("seconds"); seconds > 0 {
		asked.end = now.Add(time.Duration(seconds * float64(time.Second)))
		if before, down := a.held[asked.name]; down && now.After(before.end) {
			return NotYet // the game must see it up for one frame, or it is no new press
		} else if down {
			return nil // asked again while it is down: it is the same press
		}
	}
	a.held[asked.name] = asked
	return nil
}

func (a *Agent) look() string {
	now := a.game.State()
	text, err := json.Marshal(now)
	if err != nil { // most likely a NaN or an infinity, for which encoding/json refuses the whole state
		markOdd(reflect.ValueOf(&now).Elem(), 0)
		text, err = json.Marshal(now)
	}
	if err != nil {
		text, _ = json.Marshal(Args{"error": "State: " + err.Error()})
	}
	state := strings.ReplaceAll(string(text), "-8.765432e+37", "null")
	if state[0] != '{' || state == "{}" {
		state = `{"value":` + state + `}`
	}
	return state
}

// markOdd puts a number that no game has in the place of every NaN and infinity. It changes copies, never the game.
func markOdd(v reflect.Value, depth int) {
	switch kind := v.Kind(); {
	case kind == reflect.Struct:
		for i := range v.NumField() {
			markOdd(v.Field(i), depth+1)
		}
	case !v.CanSet() || depth > 100: // a private field is not in the JSON. A ring of pointers is an error there
	case v.CanFloat() && (math.IsNaN(v.Float()) || math.IsInf(v.Float(), 0)):
		v.SetFloat(-8.765432e+37) // reads the same as a float32 and as a float64
	case kind == reflect.Array || kind == reflect.Slice && !v.IsNil():
		if kind == reflect.Slice {
			v.Set(reflect.AppendSlice(reflect.MakeSlice(v.Type(), 0, v.Len()), v))
		}
		for i := range v.Len() {
			markOdd(v.Index(i), depth+1)
		}
	case kind == reflect.Map && !v.IsNil():
		all := reflect.MakeMap(v.Type())
		for _, key := range v.MapKeys() {
			one := reflect.New(v.Type().Elem()).Elem()
			one.Set(v.MapIndex(key))
			markOdd(one, depth+1)
			all.SetMapIndex(key, one)
		}
		v.Set(all)
	case (kind == reflect.Pointer || kind == reflect.Interface) && !v.IsNil():
		one := reflect.New(v.Elem().Type())
		one.Elem().Set(v.Elem())
		markOdd(one.Elem(), depth+1)
		if kind == reflect.Interface {
			one = one.Elem()
		}
		v.Set(one)
	}
}

// Down tells whether the agent holds this Button.
func (a *Agent) Down(action string) bool { _, down := a.held[action]; return down }

// Axis is how far the agent pushes this Stick, from -1 to 1.
func (a *Agent) Axis(action, axis string) float64 {
	return max(-1, min(1, a.held[action].args.Float(axis)))
}

// Title wants your window's title once a frame. It gives one back when the window must show another: with a mark at the
// end, while two windows look the same to TakeTurn, and later without it. "" when there is nothing to do.
func (a *Agent) Title(own string) string {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.tools == nil || a.title == own+a.mark {
		return ""
	}
	a.title = own + a.mark
	return a.title
}

// Caught notes a panic and lets it go on, so that the game ends as it did before. Go has no hook for all panics, so the
// function that makes a frame must defer this, before anything else in it: defer agent.Caught()
func (a *Agent) Caught() {
	if a.tools == nil {
		return
	}
	if why := recover(); why != nil { // this works only in the deferred function itself
		a.crashed(fmt.Sprint(why))
		panic(why) // the trace still shows the first place, because its stack is not gone yet
	}
}

// crashed keeps the first one and counts the later ones. It holds the end of the game back until TakeTurn has read it,
// one second at most.
func (a *Agent) crashed(message string) {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.crash == nil {
		var last struct{ Step, Time any }
		_ = json.Unmarshal([]byte(a.state), &last) // a game without them has null there
		a.crash = Args{"message": message, "where": where(), "step": last.Step, "t": last.Time}
	} else {
		a.crash["more"] = a.crash.Float("more") + 1
	}
	for end := time.Now().Add(time.Second); ; {
		if a.asked != nil {
			a.asked.done <- errors.New("the game crashed. get_state tells where")
			a.asked = nil
		}
		if a.told || !a.connected || time.Now().After(end) {
			break
		}
		a.mu.Unlock()
		time.Sleep(5 * time.Millisecond)
		a.mu.Lock()
	}
	a.told, a.busy = true, false // a game that catches its panics plays on, and is not held back again
}

// where is the line that panicked, as file.go:88: the first one on the stack that is not the runtime's own.
func where() string {
	for skip := 3; ; skip++ { // above this one are crashed and Caught
		if at, file, line, ok := runtime.Caller(skip); !ok {
			return "unknown.go:0"
		} else if !strings.HasPrefix(runtime.FuncForPC(at).Name(), "runtime.") {
			return fmt.Sprintf("%s:%d", path.Base(file), line)
		}
	}
}

// --- The socket's side, on its own goroutine ---

type found struct{ URL, Session, Token, Error, Code string }

func (a *Agent) keepConnected() {
	if given := os.Getenv("TAKETURN_TTIC_URL"); given != "" { // the TakeTurn library says where to connect in this way
		a.talk(found{URL: given, Session: os.Getenv("TAKETURN_TTIC_SESSION"), Token: os.Getenv("TAKETURN_TTIC_TOKEN")})
		return
	}
	page := fmt.Sprintf("%x%x", os.Getpid(), time.Now().UnixNano())
	for try := 1; ; {
		at, pause := a.findHost(page, try), time.Second // a command waits three seconds for a game that is looking
		if at.Error == "replaced" {
			return // a newer window of the game has the connection
		} else if at.Error == "ambiguous" { // two windows have the same title, so the host asks for a mark in ours
			a.locked(func() { a.mark = " " + at.Code })
			pause = time.Second / 4
		} else if at.URL != "" {
			served, refused := a.talk(at)
			pause = time.Second / 4
			if refused {
				return
			} else if served {
				try = 1
			} else if try++; try > 3 {
				try, pause = 3, 2*time.Second
			}
		}
		time.Sleep(pause)
	}
}

// findHost gives the first answer that says where to connect, or why not yet.
func (a *Agent) findHost(page string, try int) (at found) {
	query := url.Values{"name": {a.game.Name}, "page": {page}, "try": {fmt.Sprint(try)}, "pid": {fmt.Sprint(os.Getpid())}}
	a.locked(func() { query.Set("title", a.title) })
	first, last := 47800, 47809 // taketurn-host listens on the first free one of these
	if given := os.Getenv("TAKETURN_PORT"); given != "" {
		first, _ = strconv.Atoi(given)
		last = first
	}
	for port := first; port <= last && at.URL+at.Error == ""; port++ {
		if l, err := get(port, "/connect?"+query.Encode(), "Connection: close"); err == nil {
			_ = json.NewDecoder(l.in).Decode(&at) // another program's answer has neither of the two
			l.Close()
		}
	}
	return at
}

// line is a connection to this computer. Nothing here can dial another one.
type line struct {
	net.Conn
	in *bufio.Reader
}

// get sends one GET and reads the answer as far as its headers.
func get(port int, path string, headers string) (line, error) {
	address := fmt.Sprintf("127.0.0.1:%d", port)
	// Windows takes two seconds to say that a port is closed. An open one answers at once.
	conn, err := net.DialTimeout("tcp4", address, 100*time.Millisecond)
	if err != nil {
		return line{}, err
	}
	l := line{conn, bufio.NewReader(conn)}
	_ = l.SetDeadline(time.Now().Add(2 * wait)) // when this or the next line fails, so does the reading
	_, _ = fmt.Fprintf(l, "GET %s HTTP/1.1\r\nHost: %s\r\nOrigin: http://127.0.0.1\r\n%s\r\n\r\n", path, address, headers)
	for text := ""; err == nil && text != "\r\n"; {
		text, err = l.in.ReadString('\n')
	}
	if err != nil {
		l.Close()
	}
	return l, err
}

// send writes one WebSocket frame. The standard wants a key and a mask from a client, to protect proxies on the way.
// There is none on this computer, so the key is always the same and the mask is zeros, which leaves the data as it is.
func (l line) send(kind byte, data []byte) error {
	frame := []byte{0x80 | kind}
	if size := len(data); size < 126 {
		frame = append(frame, 0x80|byte(size))
	} else if size < 1<<16 {
		frame = binary.BigEndian.AppendUint16(append(frame, 0x80|126), uint16(size))
	} else {
		frame = binary.BigEndian.AppendUint64(append(frame, 0x80|127), uint64(size))
	}
	_, err := l.Write(append(append(frame, 0, 0, 0, 0), data...))
	return err
}

// hear gives the next whole message, and answers a ping on the way.
func (l line) hear() (whole []byte, err error) {
	read := func(size uint64) []byte {
		part := make([]byte, size)
		if err == nil {
			_, err = io.ReadFull(l.in, part)
		}
		return part
	}
	for err == nil {
		head := read(2)
		size := uint64(head[1])
		if size == 126 {
			size = uint64(binary.BigEndian.Uint16(read(2)))
		} else if size == 127 {
			size = binary.BigEndian.Uint64(read(8))
		}
		if size > uint64(1<<24-len(whole)) {
			return nil, errors.New("the message is too long")
		}
		part := read(size)
		switch kind := head[0] & 0x0f; {
		case kind == 8: // goodbye
			_ = l.send(8, nil)
			return nil, io.EOF
		case kind == 9: // ping
			_ = l.send(10, part)
		case kind < 3:
			whole = append(whole, part...)
			if head[0]&0x80 != 0 { // the last part
				return whole, err
			}
		}
	}
	return nil, err
}

type message struct {
	ID                    json.RawMessage
	Method                string
	Params, Result, Error Args
}

// talk is one connection, from dialing to its end. served: the host took this game. refused: it will never take it.
func (a *Agent) talk(at found) (served, refused bool) {
	rest, here := strings.CutPrefix(at.URL, "ws://127.0.0.1:")
	number, path, _ := strings.Cut(rest, "/") // in "ws://127.0.0.1:80@other.host/" this is no number
	port, err := strconv.ParseUint(number, 10, 16)
	if !here || err != nil || strings.ContainsAny(path, " \r\n") {
		return false, true
	}
	l, err := get(int(port), "/"+path, "Connection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\n"+
		"Sec-WebSocket-Key: VGFrZVR1cm4gZW5kcG9pbg==")
	if err != nil {
		return false, false
	}
	defer l.Close()
	hello, _ := json.Marshal(Args{"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": Args{
		"sessionId": at.Session, "token": at.Token, "protocolVersion": []int{1},
		"application": Args{"name": a.game.Name, "version": a.game.Version, "language": "go"}}})
	_ = l.SetDeadline(time.Now().Add(wait))
	_ = l.send(1, hello)
	var reply message
	for reply.ID == nil {
		data, err := l.hear()
		if err != nil {
			return false, false
		}
		_ = json.Unmarshal(data, &reply) // what cannot be read has no id
	}
	if reply.Result["status"] != "registered" {
		log.Printf("TakeTurn: the host refused this game: %v", reply.Error["message"])
		return false, reply.Error.Int("code") == -32600
	}
	_ = l.SetDeadline(time.Time{})
	a.locked(func() { a.mark, a.connected = "", true })
	for data, err := l.hear(); err == nil; data, err = l.hear() {
		var request message
		_ = json.Unmarshal(data, &request)
		if request.ID == nil || string(request.ID) == "null" {
			continue
		}
		answer := Args{"jsonrpc": "2.0", "id": request.ID}
		if result, code, err := a.answer(request); err != nil {
			answer["error"] = Args{"code": code, "message": err.Error()}
		} else {
			answer["result"] = result
		}
		text, _ := json.Marshal(answer)
		if l.send(1, text) == nil {
			a.locked(func() { a.told = a.told || a.shown })
		}
	}
	a.locked(func() { a.connected, a.letGo = false, true })
	return true, false
}

// answer gives the result of one request, or the code and the words of an error.
func (a *Agent) answer(request message) (result any, code int, err error) {
	switch request.Method {
	case "resources/list":
		return Args{"resources": []any{}}, 0, nil
	case "tools/list":
		list := []any{}
		for _, name := range slices.Sorted(maps.Keys(a.tools)) {
			tool, required := a.tools[name], []string{}
			for arg, schema := range tool.Args {
				if schema["default"] == nil {
					required = append(required, arg)
				}
			}
			list = append(list, Args{"name": name, "description": tool.About,
				"inputSchema": Args{"type": "object", "properties": tool.Args, "required": required}})
		}
		return Args{"tools": list}, 0, nil
	case "tools/call":
		name, _ := request.Params["name"].(string)
		tool, there := a.tools[name]
		if !there {
			return nil, -32601, fmt.Errorf("Tool not found: %s", name)
		}
		args := Args{}
		given, _ := request.Params["arguments"].(map[string]any)
		maps.Copy(args, given)
		if err := check(tool.Args, args); err != nil {
			return nil, -32602, fmt.Errorf("Invalid params: %w", err)
		}
		body, err := tool.answer(args)
		text, _ := json.Marshal(body)
		if err != nil {
			body, text = Args{"error": err.Error()}, []byte(err.Error())
		}
		return Args{"content": []any{Args{"type": "text", "text": string(text)}}, "structuredContent": body, "isError": err != nil}, 0, nil
	}
	return nil, -32601, fmt.Errorf("Method not found: %s", request.Method)
}

// learn makes the table of all tools, and what describe tells.
func (a *Agent) learn() {
	seed, zero := map[string]Schema{"seed": {"type": "integer", "default": 1}}, map[string]Schema{"seed": {"type": "integer", "default": 0}}
	acts := map[string]Schema{"acts": {"type": "string", "enum": []string{"driver", "keys", "both"}}}
	reset := func(args Args) error { return a.game.Reset(args.Int("seed")) }
	testers := map[string]Tool{"reset": {About: "Start again. The same seed gives the same run", Args: seed, Run: reset}}
	maps.Copy(testers, a.game.Tools)
	actions := maps.Collect(maps.All(a.game.Actions))
	about := Args{"name": a.game.Name, "version": a.game.Version, "about": maps.Collect(maps.All(a.game.About)),
		"actions": actions, "tools": testers, "profile": []string{"taketurn.readiness", "taketurn.state", "taketurn.reset"},
		"notes": []string{"State moves between two reads unless the game is paused or over."}}
	// The first five are answered from the last frame, on the socket's goroutine. All others are work for the game's own.
	a.tools = map[string]Tool{
		"get_state":      {About: "The game now. describe explains it", answer: func(Args) (any, error) { return a.now(), nil }},
		"taketurn.state": {About: "get_state, under state", answer: func(Args) (any, error) { return Args{"state": a.now()}, nil }},
		"describe":       {About: "What each value and action means", answer: func(Args) (any, error) { return about, nil }},
		"set_acts":       {About: "Who presses", Args: acts, answer: func(args Args) (any, error) { return Args{"acts": args["acts"]}, nil }},
		"taketurn.readiness": {About: "Can it take a reset?", answer: func(Args) (any, error) {
			a.mu.Lock()
			defer a.mu.Unlock()
			if a.lastFrame.IsZero() {
				return Args{"ready": false, "detail": "loading"}, nil
			}
			return Args{"ready": true}, nil
		}},
		"taketurn.reset": {About: "reset, by seed", Args: zero, answer: func(args Args) (any, error) {
			if err := check(a.tools["reset"].Args, args); err != nil {
				return nil, err
			}
			return Args{"reset": true}, a.ask("reset", args)
		}},
	}
	for _, list := range []map[string]Tool{a.tools, testers, actions} {
		for name, tool := range list {
			if tool.answer == nil {
				tool.answer = func(args Args) (any, error) { return Args{}, a.ask(name, args) }
			}
			schemas, _ := json.Marshal(maps.Collect(maps.All(tool.Args))) // after JSON, every number is a float64
			tool.Args = nil
			_ = json.Unmarshal(schemas, &tool.Args)
			list[name], a.tools[name] = tool, tool
		}
	}
}

// now is the last frame with the crash, if there was one.
func (a *Agent) now() json.RawMessage {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.shown = a.crash != nil
	crash, _ := json.Marshal(a.crash)
	return json.RawMessage(strings.TrimSuffix(a.state, "}") + `,"crash":` + string(crash) + "}")
}

// ask gives a call to the game, and waits for the frame that does it.
func (a *Agent) ask(name string, args Args) error {
	mine, late := &call{name: name, args: args, done: make(chan error, 1)}, false
	a.locked(func() { a.asked = mine })
	for !late {
		select {
		case err := <-mine.done:
			return err
		case <-time.After(wait):
			a.locked(func() { // once the game has begun with it, it may need as long as it likes
				if late = a.asked == mine && !a.busy && time.Since(a.lastFrame) > wait; late {
					a.asked = nil
				}
			})
		}
	}
	return errors.New("the game drew no frame in 5 seconds")
}

// check fills in the defaults, and says what is wrong with the arguments.
func check(schemas map[string]Schema, args Args) error {
	kinds := map[string]string{"float64": "number", "string": "string", "bool": "boolean", "[]interface {}": "array",
		"map[string]interface {}": "object"}
	for name, schema := range schemas {
		if _, there := args[name]; !there {
			args[name] = schema["default"]
		}
		number, want, kind := args.Float(name), schema["type"], kinds[fmt.Sprintf("%T", args[name])]
		if want == "integer" && kind == "number" && number == math.Trunc(number) {
			kind = "integer"
		}
		least, low := schema["minimum"].(float64)
		most, high := schema["maximum"].(float64)
		choice, listed := schema["enum"].([]any)
		if want != nil && want != kind {
			return fmt.Errorf("'%s' must be of type %s", name, want)
		} else if low && number < least || high && number > most || listed && !slices.Contains(choice, args[name]) {
			rule, _ := json.Marshal(schema)
			return fmt.Errorf("'%s' must fit %s", name, rule)
		}
	}
	return nil
}
