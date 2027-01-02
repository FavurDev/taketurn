---
title: Add TakeTurn to a desktop game
description: Let your agent play your desktop game by rules it writes itself. There is a ready-made file for Godot, Rust, Python, C#, C++, Java and Go.
---

# Add TakeTurn to a desktop game

Let your agent play your desktop game by rules it writes itself, and change a rule while the game runs. One ready-made file connects it, and the file sleeps when your players play. There is one for Godot 4, Rust, Python, C#, C++, Java and Go.

## Get the file

In your game's folder:

```bash
taketurn-host add-endpoint .
```

<div class="out" markdown>
```text
Added taketurn/taketurn_endpoint.gd. The first lines say how to use it.
```
</div>

It looks at your project and picks the file for your engine or language. To choose for yourself, name one: `taketurn-host add-endpoint . --for rust`.

## Say what your game shares

=== "Godot 4"

    Make `taketurn/game.gd` beside the new file. It names what the player can see and do. `stick` and `button` take names from your input map, so each action goes through your game's own controls:

    ```gdscript
    extends "taketurn_endpoint.gd"

    func _init() -> void:
        about = {"player": "Where the player stands, in px"}
        state = _see
        actions = {
            "move": stick("left", "right"),
            "jump": button("jump", "Jump, if on the ground"),
        }

    func _see() -> Dictionary:
        var game := scene()
        return {"player": game.player.position, "score": game.score, "over": game.over, "won": game.won}
    ```

    Then load it from your main scene. A release build leaves it out:

    ```gdscript
    func _ready():
        if OS.is_debug_build() and ResourceLoader.exists("res://taketurn/game.gd"):
            load("res://taketurn/game.gd").new().join(self)
    ```

    A position goes in as it is, and arrives as `x` and `z`. `reset` loads your scene again, until you write one of your own.

=== "Rust"

    Add `mod taketurn;` to `main.rs`, and this to `Cargo.toml`:

    ```toml
    serde = { version = "1", features = ["derive"] }
    serde_json = "1"
    tungstenite = { version = "0.30", default-features = false, features = ["handshake"] }
    ```

    Start it once, then call it once a frame, before the game moves:

    ```rust
    let mut agent = taketurn::start("My Game", env!("CARGO_PKG_VERSION"), describe);

    // in your game loop
    if let Some(agent) = &mut agent {
        agent.frame(&mut game, act, look);
        if let Some(title) = agent.title("My Game") { window.set_title(&title); }
    }
    ```

    `look` answers what a good player looks at, `act` does what is asked, and `describe` says what there is to do:

    ```rust
    fn look(game: &Game) -> serde_json::Value {
        serde_json::json!({"x": game.x, "time": game.time, "over": game.over})
    }

    fn act(game: &mut Game, call: &taketurn::Call) -> Result<(), String> {
        match call.name.as_str() {
            "move" => game.stick = call.get("x")?,
            "jump" => game.jump.press(call.get("seconds")?), // a taketurn::Press. Your game asks game.jump.down()
            "let_go" => (game.stick, game.jump) = Default::default(),
            "reset" => *game = Game::new(call.get("seed")?),
            other => return Err(format!("{other} is not written yet")),
        }
        Ok(())
    }

    fn describe() -> serde_json::Value {
        serde_json::json!({"about": {"x": "Where the player stands, in px"}, "actions": {
            "move": {"about": "Walk. Holds until changed. 0 stops", "args": {"x": {"type": "number", "default": 0}}},
            "jump": {"about": "Jump", "args": {"seconds": {"type": "number", "default": 0.1}}},
        }})
    }
    ```

=== "Python and Pygame"

    ```python
    import taketurn_endpoint as taketurn

    def see():  # what a good player looks at
        return {"player": player.pos, "score": score, "over": over}

    def reset(seed: int = 1):
        "A new run. The same seed gives the same run"
        random.seed(seed)
        new_game()

    taketurn.connect(
        "My Game", see,
        actions={
            "move": taketurn.stick(pygame.K_LEFT, pygame.K_RIGHT),
            "jump": taketurn.button(pygame.K_SPACE, "Jump"),
        },
        tools={"reset": reset},
    )
    ```

    Then two lines in your game loop:

    ```python
    keys = taketurn.pressed()  # in place of pygame.key.get_pressed()
    taketurn.frame()           # once a frame
    ```

    A position goes in as it is, and arrives as `x` and `z`. The file needs no package, and works with Python 3.9 or newer.

=== "C#"

    ```csharp
    readonly TakeTurnStick move = new TakeTurnStick();    // your input code asks these beside the real keys
    readonly TakeTurnButton jump = new TakeTurnButton();  // if (spaceIsDown || jump.Down)

    taketurn = new TakeTurnEndpoint("My Game");
    taketurn.State = () => new Dictionary<string, object> { ["player"] = player, ["score"] = score, ["over"] = over };
    taketurn.AddStick("move", "Walk. Holds until changed. 0 stops", move);
    taketurn.AddButton("jump", "Jump, from the ground", jump);
    taketurn.AddTool("reset", "Start again", args => NewGame(args.Whole("seed")), ("seed", 1));
    taketurn.Start();
    ```

    Then call `taketurn.Frame()` first in every update. Where you catch an error of the game yourself, add `taketurn.Crashed(error)`.

=== "C++"

    Make a file `taketurn.cpp` that holds only these two lines:

    ```cpp
    #define TAKETURN_IMPLEMENTATION
    #include "taketurn.hpp"
    ```

    Then, in your game:

    ```cpp
    taketurn::Endpoint agent;
    agent.name = "My Game";
    agent.state = [&] { return taketurn::Json{{"player", player}, {"score", score}, {"over", over}}; };
    agent.stick("move", "Walk. Holds until changed. 0 stops");
    agent.button("jump", "Jump, from the ground");
    agent.tool("reset", "Start again", {{"seed", 1}}, [&](const taketurn::Json& args) {
        new_game(args["seed"].number<int>());
        return nullptr;
    });
    agent.start(argc, argv);
    ```

    Call `agent.frame()` once a frame, before your own input. Your input code then asks `agent.axis("x")` and `agent.pressed("jump")` beside the real keys. MinGW needs `-lws2_32`.

=== "Java"

    Put your class's `package` line at the top of the file. Java 17 or newer.

    ```java
    final TakeTurnEndpoint.Stick move = new TakeTurnEndpoint.Stick();    // your input code asks these beside the real keys
    final TakeTurnEndpoint.Button jump = new TakeTurnEndpoint.Button();  // if (spaceIsDown || jump.down())
    record Look(Point player, int score, boolean over) {}                // what a good player looks at

    taketurn = new TakeTurnEndpoint("My Game", "1.0.0", title -> window.setTitle(title));
    taketurn.state(() -> new Look(player, score, over));
    taketurn.stick("move", "Walk. Holds until changed. 0 stops", move, false);
    taketurn.button("jump", "Jump, from the ground", jump);
    taketurn.tool("reset", "Start again", Map.of("seed", 1), args -> newGame(args.whole("seed")));
    taketurn.start(args);  // what main was given
    ```

    Then call `taketurn.frame()` once a frame, before the game moves.

=== "Go"

    ```go
    var agent taketurn.Agent

    agent.Start(taketurn.Game{
        Name: "My Game", Version: "1.0.0",
        State: func() any {
            return map[string]any{"x": game.x, "time": game.time, "over": game.over}
        },
        Reset:   func(seed int) error { *game = *newGame(seed); return nil },
        Actions: map[string]taketurn.Tool{"move": taketurn.Stick("Walk", "x"), "jump": taketurn.Button("Jump", 0.1)},
    })
    ```

    Then these go first in the function that makes one frame:

    ```go
    defer agent.Caught() // tells TakeTurn of a panic, which then goes on
    agent.Frame()
    ```

    Your input code asks `agent.Axis("move", "x")` and `agent.Down("jump")` beside the real keys. Go 1.23 or newer.

## Say how your game starts

Put it in `taketurn.json`, in the same folder:

=== "Godot 4"

    ```json
    { "name": "My Game", "url": "C:/Godot/Godot.exe", "args": ["--path", "."], "rate": 60 }
    ```

=== "Rust"

    ```json
    { "name": "My Game", "url": "target/debug/my-game", "rate": 60 }
    ```

=== "Python and Pygame"

    ```json
    { "name": "My Game", "url": ".venv/Scripts/python.exe", "args": ["main.py"], "rate": 60 }
    ```

    On Linux, it is `.venv/bin/python`.

=== "C#, C++ and Go"

    ```json
    { "name": "My Game", "url": "build/my-game", "rate": 60 }
    ```

=== "Java"

    ```json
    { "name": "My Game", "url": "C:/Java/bin/java.exe", "args": ["-jar", "build/my-game.jar"], "rate": 60 }
    ```

`name` is the start of your window's title. `rate` is how many times a second your game draws.

## Open and check

```bash
taketurn-host open
taketurn-host check
```

<div class="out" markdown>
```text
Connected to Hop. I can see: player, gaps.
player.x went from 200.00 to 321.33. It works.
```
</div>

That is Hop, our small test game for Godot. From here everything is the same as for a browser game: [write a script](scripts.md), then [save a win as a test](attempts.md).

- **After you change your game,** run `taketurn-host open` again. It starts your newest build.
- **To choose what the panel shows,** give a value a note with `show`, and `label` if its name says little: `"player.health": { "about": "0 to 100", "show": true, "label": "Health" }`. Without one, the panel picks the values that your rules read most.
- **To replay a run,** your game needs a seed, fixed steps and a tape of its own. The files for web games can write that tape for you, and the ones for engines cannot yet.
- **When your game hits an error,** the attempt shows its message, with the file and the line.
- **When your players play,** the file stays asleep. It wakes only for a game started with `?taketurn=1`, which `taketurn-host open` adds, and it talks to your own computer only.

Your language isn't here? [Desktop games from Python](native.md) shows how to play any game with the library alone.
