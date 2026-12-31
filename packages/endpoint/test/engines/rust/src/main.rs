//! Hop: spikes roll in from the right. Jump over eight of them. It has no window, only its numbers.

#[path = "../../../../rust/taketurn.rs"]
mod taketurn;

use std::collections::VecDeque;
use std::thread;
use std::time::{Duration, Instant};

use serde::Serialize;
use serde_json::{Value, json};

const GROUND: f32 = 420.0;
const TO_WIN: usize = 8;
const STEP: f32 = 1.0 / 60.0;

struct Game {
    x: f32,
    z: f32,
    up: f32,
    spikes: VecDeque<f32>,
    gaps: Vec<f32>,
    next: f32,
    sent: usize,
    passed: usize,
    time: f32,
    over: bool,
    won: bool,
    tripped: bool,
    /// The player's hands.
    stick: f32,
    jump: taketurn::Press,
}

impl Game {
    fn new(seed: u64) -> Game {
        let mut dice = seed;
        let gaps = (0..TO_WIN).map(|_| 0.9 + (roll(&mut dice) % 701) as f32 / 1000.0).collect();
        Game {
            x: 200.0,
            z: GROUND,
            up: 0.0,
            spikes: VecDeque::new(),
            gaps,
            next: 1.0,
            sent: 0,
            passed: 0,
            time: 0.0,
            over: false,
            won: false,
            tripped: false,
            stick: 0.0,
            jump: Default::default(),
        }
    }

    fn update(&mut self) {
        let jump = self.jump.down();
        if self.over {
            return;
        }
        if self.tripped {
            println!("{}", self.spikes[99]);
        }
        self.time += STEP;
        self.x = (self.x + self.stick * 260.0 * STEP).clamp(40.0, 600.0);
        if self.z >= GROUND && jump {
            self.up = 640.0;
        }
        self.up -= 1700.0 * STEP;
        self.z = (self.z - self.up * STEP).min(GROUND);
        self.next -= STEP;
        if self.next <= 0.0 {
            self.next = self.gaps[self.sent % TO_WIN];
            self.sent += 1;
            self.spikes.push_back(1000.0);
        }
        for spike in &mut self.spikes {
            *spike -= 380.0 * STEP;
        }
        while self.spikes.front().is_some_and(|spike| *spike < -20.0) {
            self.spikes.pop_front();
            self.passed += 1;
        }
        let hit = self.z > GROUND - 40.0 && self.spikes.iter().any(|spike| (spike - self.x).abs() < 30.0);
        self.won = !hit && self.passed >= TO_WIN;
        self.over = hit || self.won;
    }
}

/// The next number of a seeded row (splitmix64).
fn roll(dice: &mut u64) -> u64 {
    *dice = dice.wrapping_add(0x9e37_79b9_7f4a_7c15);
    let mut z = *dice;
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    z ^ (z >> 31)
}

fn main() {
    let mut game = Game::new(1);
    let mut agent = taketurn::start("Hop", env!("CARGO_PKG_VERSION"), describe);
    let mut next = Instant::now();
    loop {
        if let Some(agent) = &mut agent {
            agent.frame(&mut game, act, look);
            if let Some(title) = agent.title("Hop") {
                println!("title: {title}");
            }
        }
        game.update();
        next += Duration::from_secs_f32(STEP);
        thread::sleep(next.saturating_duration_since(Instant::now()));
    }
}

// --- What TakeTurn may see and do ---

#[derive(Serialize)]
struct Place {
    x: f32,
    z: f32,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
struct State<'a> {
    player: Place,
    spike: Option<f32>,
    passed: usize,
    gaps: &'a [f32],
    time: f32,
    over: bool,
    won: bool,
    killed_by: Option<&'static str>,
}

fn look(game: &Game) -> State<'_> {
    State {
        player: Place { x: game.x, z: game.z },
        spike: game.spikes.iter().map(|spike| spike - game.x).find(|away| *away > -40.0),
        passed: game.passed,
        gaps: &game.gaps,
        time: game.time,
        over: game.over,
        won: game.won,
        killed_by: (game.over && !game.won).then_some("spike"),
    }
}

fn act(game: &mut Game, call: &taketurn::Call) -> Result<(), String> {
    match call.name.as_str() {
        "move" => game.stick = call.get::<f32>("x")?.clamp(-1.0, 1.0),
        "jump" => game.jump.press(call.get("seconds")?),
        "trip" => game.tripped = true,
        "let_go" => (game.stick, game.jump) = Default::default(),
        "reset" => *game = Game::new(call.get::<i64>("seed")? as u64),
        other => return Err(format!("{other} is not written yet")),
    }
    Ok(())
}

fn describe() -> Value {
    json!({
        "about": {
            "player": "z is the height on screen. 420 is the ground",
            "spike": "How far away the next spike is. null when there is none",
            "passed": "Spikes behind you. Eight win",
        },
        "actions": {
            "move": {"about": "Walk. Holds until changed. 0 stops", "args": {"x": {"type": "number", "default": 0}}, "example": {"x": 1}},
            "jump": {"about": "Jump, from the ground", "args": {"seconds": {"type": "number", "default": 0.1, "minimum": 0.02, "maximum": 10}}},
            "trip": {"about": "A mistake, for the test", "args": {}},
        },
    })
}
