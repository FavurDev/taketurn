//! TakeTurn endpoint 1.0.0 for Rust. MIT license. Does nothing unless the game is started with ?taketurn=1.
//! Lets TakeTurn (https://github.com/FavurDev/taketurn) read your running game and act in it.
//! It talks to 127.0.0.1 and to no other address, and from then on it only answers what it is asked.
//! Put this file beside your main.rs, `mod taketurn;` into main.rs, and this into Cargo.toml:
//!     serde = { version = "1", features = ["derive"] }
//!     serde_json = "1"
//!     tungstenite = { version = "0.30", default-features = false, features = ["handshake"] }
//!
//! Then, in your game:
//!     let mut agent = taketurn::start("My Game", env!("CARGO_PKG_VERSION"), describe); // None without ?taketurn=1
//!     if let Some(agent) = &mut agent { // once a frame, before the game moves
//!         agent.frame(&mut game, act, look);
//!         if let Some(title) = agent.title("My Game") { window.set_title(&title); }
//!     }
//!     fn look(game: &Game) -> serde_json::Value { // what a good player looks at. Your own Serialize struct works too
//!         serde_json::json!({"x": game.x, "time": game.time, "over": game.over})
//!     }
//!     fn act(game: &mut Game, call: &taketurn::Call) -> Result<(), String> {
//!         match call.name.as_str() {
//!             "move" => game.stick = call.get("x")?,
//!             "jump" => game.jump.press(call.get("seconds")?), // a taketurn::Press. The game asks game.jump.down()
//!             "let_go" => (game.stick, game.jump) = Default::default(), // before a reset, and when TakeTurn is gone
//!             "reset" => *game = Game::new(call.get("seed")?),
//!             other => return Err(format!("{other} is not written yet")),
//!         }
//!         Ok(())
//!     }
//!     fn describe() -> serde_json::Value { // "tools" is the same for a tester. It has reset {seed} already
//!         serde_json::json!({"about": {"x": "Where the player stands, in px"}, "actions": {
//!             "move": {"about": "Walk. Holds until changed. 0 stops", "args": {"x": {"type": "number", "default": 0}}},
//!             "jump": {"about": "Jump", "args": {"seconds": {"type": "number", "default": 0.1, "minimum": 0.02, "maximum": 10}}},
//!         }})
//!     }
//! In Bevy, wrap it: `#[derive(Resource)] struct TakeTurn(taketurn::Agent);`. When start gives one, insert it and add
//! this system to PreUpdate, after the input systems. act and look get the World:
//! `fn play(world: &mut World) { world.resource_scope(|world, mut agent: Mut<TakeTurn>| agent.0.frame(world, act, look)); }`
#![allow(dead_code)] // a game need not use every helper

use std::io::{Read, Write};
use std::net::{Ipv4Addr, SocketAddr, TcpStream};
use std::sync::{Arc, Condvar, Mutex, MutexGuard};
use std::thread::{self, ThreadId};
use std::time::{Duration, Instant, SystemTime};
use std::{env, iter, mem, panic, path::Path, process};
use serde::{Serialize, de::DeserializeOwned};
use serde_json::{Map, Value, json};
use tungstenite::{Message, WebSocket};
type Answer = Result<(), String>;

const PORTS: std::ops::RangeInclusive<u16> = 47800..=47809; // taketurn-host listens on the first free one
const WAIT: Duration = Duration::from_secs(5); // for one step of connecting
/// What a reset answers while the game still loads: `Err(taketurn::NOT_YET.into())`. It is asked again on the next frame.
pub const NOT_YET: &str = "not yet";
const CRASHED: &str = "The game crashed. get_state tells where";

/// Something the agent asks for: an action or a tool from your describe, "reset" or "let_go".
/// Its arguments are checked and the defaults filled in before you see them.
#[derive(Default)]
pub struct Call {
    pub name: String,
    pub args: Map<String, Value>,
}

impl Call {
    /// An argument, as the type that you need: `let x: f32 = call.get("x")?;`
    pub fn get<T: DeserializeOwned>(&self, arg: &str) -> Result<T, String> {
        serde_json::from_value(self.args.get(arg).cloned().unwrap_or_default()).map_err(|error| format!("'{arg}': {error}"))
    }
}

/// A button that the agent holds down for a time.
#[derive(Default)]
pub struct Press(Option<Instant>);

impl Press {
    /// Asked again while it is down, it is the same press.
    pub fn press(&mut self, seconds: f32) {
        self.0.get_or_insert_with(|| Instant::now() + Duration::try_from_secs_f32(seconds).unwrap_or_default());
    }

    /// Is it down now? The game sees it up at least once before the next press.
    pub fn down(&mut self) -> bool {
        self.0 = self.0.filter(|end| Instant::now() < *end);
        self.0.is_some()
    }
}

/// What the game's thread and the socket's thread share. Never locked while the game's own code runs.
#[derive(Default)]
struct Shared {
    /// The call that waits for the next frame. There is one at a time, because the socket answers in order.
    asked: Option<Call>,
    answer: Option<Answer>,
    let_go: bool,
    /// The last frame as JSON, without its closing brace: "crash" is added when it is read.
    state: String,
    crash: Value,
    /// shown: the crash is in an answer. told: that answer is sent.
    shown: bool,
    told: bool,
    /// The game's thread is in a panic, and its end is held back.
    dying: bool,
    connected: bool,
    game: Option<ThreadId>,
    last_frame: Option<Instant>,
    /// The window's title, and the mark at its end while the host asks for one.
    title: String,
    mark: String,
}

struct Link {
    told: Value, // the answer to describe
    tools: Map<String, Value>, // {name: {"about", "args": {name: schema}}}
    shared: Mutex<Shared>,
    changed: Condvar,
}

impl Link {
    fn lock(&self) -> MutexGuard<'_, Shared> {
        self.shared.lock().unwrap_or_else(|broken| broken.into_inner())
    }

    /// The socket's side: give a call to the game's thread, and wait for the frame that does it.
    fn ask(&self, call: Call) -> Answer {
        let mut now = self.lock();
        (now.asked, now.answer) = (Some(call), None);
        let mut late = false;
        while now.answer.is_none() && !now.dying && !late {
            now = self.changed.wait_timeout(now, WAIT).unwrap_or_else(|broken| broken.into_inner()).0;
            // Once the game has taken the call, or while it loads, it may need as long as it likes.
            late = now.asked.is_some() && now.last_frame.is_none_or(|at| at.elapsed() > WAIT);
        }
        now.asked = None;
        let why = if now.dying { CRASHED } else { "The game drew no frame in 5 seconds" };
        now.answer.take().unwrap_or_else(|| Err(why.into()))
    }

    fn state(&self) -> String {
        let mut now = self.lock();
        now.shown = !now.crash.is_null();
        let comma = if now.state.len() > 1 { "," } else { "" };
        format!(r#"{}{comma}"crash":{}}}"#, now.state, now.crash)
    }
}

/// Your end of it. Keep it as long as the game runs.
pub struct Agent(Arc<Link>);

/// Start looking for TakeTurn on a thread of its own. None when nobody asked for it: no thread, no socket, no cost.
pub fn start(name: &str, version: &str, describe: impl FnOnce() -> Value) -> Option<Agent> {
    if !env::args_os().any(|arg| arg == "?taketurn=1") && env::var_os("TAKETURN_TTIC_URL").is_none() {
        return None;
    }
    let (told, tools) = learn(name, version, describe());
    let shared = Shared { state: "{".into(), title: name.into(), game: Some(thread::current().id()), ..Shared::default() };
    let link = Arc::new(Link { told, tools, shared: shared.into(), changed: Condvar::new() });
    catch_panics(Arc::clone(&link));
    let socket = Arc::clone(&link);
    thread::Builder::new().name("taketurn".into()).spawn(move || socket.keep_connected()).ok()?;
    Some(Agent(link))
}

impl Agent {
    /// Once a frame, before the game moves. Does what the agent asked, shares the state, and only then answers,
    /// so that the first look after a reset shows the new run.
    pub fn frame<'g, G, S: Serialize>(&mut self, game: &'g mut G, mut act: impl FnMut(&mut G, &Call) -> Answer, look: impl FnOnce(&'g G) -> S) {
        let (let_go, call) = {
            let mut now = self.0.lock();
            (now.game, now.last_frame) = (Some(thread::current().id()), Some(Instant::now()));
            (mem::take(&mut now.let_go), now.asked.take())
        };
        let reset = call.as_ref().is_some_and(|call| call.name == "reset");
        if let_go || reset {
            let _ = act(game, &Call { name: "let_go".into(), ..Call::default() });
        }
        let answer = call.as_ref().map(|call| act(game, call));
        if matches!(&answer, Some(Err(why)) if why == NOT_YET) {
            self.0.lock().asked = call;
            return;
        }
        let mut state = match serde_json::to_string(&look(game)) {
            Ok(text) if text.starts_with('{') => text,
            Ok(text) => format!(r#"{{"value":{text}}}"#),
            Err(error) => json!({"error": format!("look: {error}")}).to_string(),
        };
        state.pop();
        let mut now = self.0.lock();
        now.state = state;
        if reset && answer == Some(Ok(())) {
            (now.crash, now.shown, now.told) = (Value::Null, false, false);
        }
        if answer.is_some() {
            now.answer = answer;
            self.0.changed.notify_all();
        }
    }

    /// Give it your window's title once a frame. It gives one back when the window must show another:
    /// with a mark at the end, while two windows look the same to TakeTurn, and later without it.
    pub fn title(&mut self, own: &str) -> Option<String> {
        let mut now = self.0.lock();
        let title = format!("{own}{}", now.mark);
        let new = title != now.title;
        now.title.clone_from(&title);
        new.then_some(title)
    }
}

/// Note a panic of the game's thread. The first one wins, later ones are counted.
/// Hold the end of the program back until TakeTurn has read it, one second at most.
fn catch_panics(link: Arc<Link>) {
    let before = panic::take_hook();
    panic::set_hook(Box::new(move |info| {
        let mut now = link.lock();
        if now.game == Some(thread::current().id()) {
            link.changed.notify_all();
            if now.crash.is_null() {
                let last: Value = serde_json::from_str(&format!("{}}}", now.state)).unwrap_or_default();
                let says = info.payload();
                let message = says.downcast_ref::<String>().map(String::as_str).or(says.downcast_ref::<&str>().copied());
                let place = info.location().map(|at| (Path::new(at.file()).file_name().unwrap_or_default().to_string_lossy(), at.line()));
                now.crash = json!({"message": message.unwrap_or("panic"), "where": place.map(|(file, line)| format!("{file}:{line}")),
                    "step": last["step"], "t": last["time"]});
                now.dying = true;
                now = link.changed.wait_timeout_while(now, Duration::from_secs(1), |now| now.connected && !now.told)
                    .unwrap_or_else(|broken| broken.into_inner()).0;
                now.dying = false; // a game that catches its panics plays on
            } else {
                now.crash["more"] = json!(now.crash["more"].as_u64().unwrap_or(0) + 1);
                if now.asked.is_none() {
                    now.answer.get_or_insert(Err(CRASHED.into())); // for the call that it was in
                }
            }
        }
        drop(now);
        before(info);
    }));
}

enum End { Served, Failed, Refused } // of a connection

/// The socket's side, on its own thread.
impl Link {
    fn keep_connected(&self) {
        if let Ok(url) = env::var("TAKETURN_TTIC_URL") { // the TakeTurn library says where to connect in this way
            let given = |key: &str| env::var(key).unwrap_or_default();
            self.talk(&url, &json!({"session": given("TAKETURN_TTIC_SESSION"), "token": given("TAKETURN_TTIC_TOKEN")}));
            return;
        }
        let page = format!("{:x}{:x}", process::id(), SystemTime::UNIX_EPOCH.elapsed().unwrap_or_default().as_nanos());
        let mut tries = 1;
        loop {
            let found = self.find_host(&page, tries);
            let mut pause = 1000; // a command waits three seconds for a game that is looking for its host
            match found["error"].as_str() {
                Some("replaced") => return, // a newer window of the game has the connection
                Some("ambiguous") => (self.lock().mark, pause) = (format!(" {}", found["code"].as_str().unwrap_or_default()), 250),
                _ => {}
            }
            if let Some(url) = found["url"].as_str() {
                (tries, pause) = match self.talk(url, &found) {
                    End::Refused => return,
                    End::Served => (1, 250),
                    End::Failed if tries < 3 => (tries + 1, 250),
                    End::Failed => (tries, 2000),
                };
            }
            thread::sleep(Duration::from_millis(pause));
        }
    }

    /// The first host that says where to connect, or why not yet. Null when there is none.
    fn find_host(&self, page: &str, tries: u32) -> Value {
        let (name, title, pid) = (self.told["name"].as_str().unwrap_or_default(), self.lock().title.clone(), process::id());
        let query = format!("name={}&title={}&page={page}&try={tries}&pid={pid}", encoded(name), encoded(&title));
        let ports = env::var("TAKETURN_PORT").map_or(PORTS, |given| given.parse().map_or(0..=0, |port| port..=port));
        ports.filter_map(|port| get_json(port, &format!("/connect?{query}")))
            .find(|found| found["url"].is_string() || found["error"].is_string())
            .unwrap_or_default()
    }

    /// One connection, from dialing to its end.
    fn talk(&self, url: &str, found: &Value) -> End {
        let Some(port) = url.strip_prefix("ws://127.0.0.1:").and_then(|rest| rest.split('/').next()?.parse().ok()) else { return End::Refused };
        let Some((mut socket, _)) = dial(port, WAIT).and_then(|stream| tungstenite::client(url, stream).ok()) else { return End::Failed };
        let hello = json!({"jsonrpc": "2.0", "id": 1, "method": "taketurn/register", "params": {
            "sessionId": found["session"], "token": found["token"], "protocolVersion": [1],
            "application": {"name": self.told["name"], "version": self.told["version"], "language": "rust"}}});
        let _ = socket.send(Message::text(hello.to_string())); // when this fails, so does the next line
        let Some(reply) = iter::from_fn(|| hear(&mut socket)).find(|reply| reply["id"] == 1) else { return End::Failed };
        if reply["result"]["status"] != "registered" {
            eprintln!("TakeTurn: the host refused this game: {}", reply["error"]["message"]);
            return if reply["error"]["code"] == -32600 { End::Refused } else { End::Failed };
        }
        let _ = socket.get_ref().set_read_timeout(None);
        self.lock().mark.clear();
        self.lock().connected = true;
        while let Some(request) = hear(&mut socket) {
            let id = &request["id"];
            if id.is_null() {
                continue;
            }
            // A result is JSON text already: the state goes out in the order that the game gave it.
            let reply = match self.answer(&request) {
                Ok(result) => format!(r#"{{"jsonrpc":"2.0","id":{id},"result":{result}}}"#),
                Err((code, message)) => json!({"jsonrpc": "2.0", "id": id, "error": {"code": code, "message": message}}).to_string(),
            };
            if socket.send(Message::text(reply)).is_err() {
                break;
            }
            let mut now = self.lock();
            now.told = now.shown;
            self.changed.notify_all();
        }
        let mut now = self.lock();
        (now.connected, now.let_go) = (false, true);
        self.changed.notify_all();
        End::Served
    }

    fn answer(&self, request: &Value) -> Result<String, (i32, String)> {
        match request["method"].as_str().unwrap_or_default() {
            "tools/list" => Ok(json!({"tools": self.tools.iter().map(listed).collect::<Vec<_>>()}).to_string()),
            "resources/list" => Ok(json!({"resources": []}).to_string()),
            "tools/call" => {
                let params = &request["params"];
                let name = params["name"].as_str().unwrap_or_default();
                let tool = self.tools.get(name).ok_or_else(|| (-32601, format!("Tool not found: {name}")))?;
                let mut args = params["arguments"].as_object().cloned().unwrap_or_default();
                check(&tool["args"], &mut args).map_err(|wrong| (-32602, format!("Invalid params: {wrong}")))?;
                let (failed, text, body) = match self.call(name, args) {
                    Ok(body) => (false, body.clone(), body),
                    Err(why) => (true, why.clone(), json!({"error": why}).to_string()),
                };
                Ok(format!(r#"{{"content":[{{"type":"text","text":{}}}],"structuredContent":{body},"isError":{failed}}}"#, json!(text)))
            }
            other => Err((-32601, format!("Method not found: {other}"))),
        }
    }

    /// Reads are answered here from the last frame. The rest is work for the game's thread.
    fn call(&self, name: &str, mut args: Map<String, Value>) -> Result<String, String> {
        match name {
            "get_state" => Ok(self.state()),
            "taketurn.state" => Ok(format!(r#"{{"state":{}}}"#, self.state())),
            "taketurn.readiness" if self.lock().last_frame.is_none() => Ok(json!({"ready": false, "detail": "loading"}).to_string()),
            "taketurn.readiness" => Ok(json!({"ready": true}).to_string()),
            "describe" => Ok(self.told.to_string()),
            "set_acts" => Ok(json!({"acts": args["acts"]}).to_string()),
            "taketurn.reset" => {
                check(&self.tools["reset"]["args"], &mut args)?;
                self.ask(Call { name: "reset".into(), args })?;
                Ok(json!({"reset": true}).to_string())
            }
            _ => self.ask(Call { name: name.into(), args }).map(|()| "{}".into()),
        }
    }
}

/// The answer to describe, and every tool, from what the game says of itself.
fn learn(name: &str, version: &str, game: Value) -> (Value, Map<String, Value>) {
    let seed = |default: i64| json!({"seed": {"type": "integer", "default": default}});
    let part = |key: &str| game[key].as_object().cloned().unwrap_or_default();
    let mut testers = Map::new();
    testers.insert("reset".into(), json!({"about": "Start again. The same seed gives the same run", "args": seed(1)}));
    testers.extend(part("tools"));
    let mut tools = testers.clone();
    tools.extend(part("actions"));
    for (name, about, args) in [
        ("get_state", "The game now. describe explains it", json!({})),
        ("describe", "What each value and action means", json!({})),
        ("set_acts", "Who presses", json!({"acts": {"type": "string", "enum": ["driver", "keys", "both"]}})),
        ("taketurn.state", "get_state, under state", json!({})),
        ("taketurn.readiness", "Can it take a reset?", json!({})),
        ("taketurn.reset", "reset, by seed", seed(0)),
    ] {
        tools.insert(name.into(), json!({"about": about, "args": args}));
    }
    let told = json!({"name": name, "version": version, "about": part("about"), "actions": part("actions"), "tools": testers,
        "profile": ["taketurn.readiness", "taketurn.state", "taketurn.reset"],
        "notes": ["State moves between two reads unless the game is paused or over."]});
    (told, tools)
}

fn listed((name, tool): (&String, &Value)) -> Value {
    let args = tool["args"].as_object().cloned().unwrap_or_default();
    let required: Vec<&String> = args.iter().filter(|(_, schema)| schema.get("default").is_none()).map(|(arg, _)| arg).collect();
    json!({"name": name, "description": tool["about"].as_str().unwrap_or_default(), "inputSchema": {"type": "object", "properties": args, "required": required}})
}

/// Fill in the defaults, and say what is wrong with the arguments.
fn check(schemas: &Value, args: &mut Map<String, Value>) -> Result<(), String> {
    for (key, schema) in schemas.as_object().into_iter().flatten() {
        if !args.contains_key(key) {
            args.insert(key.clone(), schema.get("default").ok_or_else(|| format!("missing '{key}'"))?.clone());
        }
        let given = &mut args[key];
        let number = given.as_f64().unwrap_or_default();
        let kind = schema["type"].as_str().unwrap_or_default();
        if kind == "integer" && given.is_f64() && number.fract() == 0.0 {
            *given = json!(number as i64); // 3.0 is an integer too
        }
        let right = match kind {
            "number" => given.is_number(),
            "integer" => given.is_i64() || given.is_u64(),
            "string" => given.is_string(),
            "boolean" => given.is_boolean(),
            "array" => given.is_array(),
            "object" => given.is_object(),
            _ => true,
        };
        let rules = [
            (right, format!("of type {kind}")),
            (schema["enum"].as_array().is_none_or(|allowed| allowed.contains(given)), format!("one of {}", schema["enum"])),
            (schema["minimum"].as_f64().is_none_or(|least| number >= least), format!("{} or more", schema["minimum"])),
            (schema["maximum"].as_f64().is_none_or(|most| number <= most), format!("{} or less", schema["maximum"])),
        ];
        if let Some((_, rule)) = rules.iter().find(|(kept, _)| !kept) {
            return Err(format!("'{key}' must be {rule}"));
        }
    }
    Ok(())
}

/// A connection to this computer, and to nothing else.
fn dial(port: u16, patience: Duration) -> Option<TcpStream> {
    // Windows takes two seconds to say that a port is closed. An open one answers at once.
    let stream = TcpStream::connect_timeout(&SocketAddr::from((Ipv4Addr::LOCALHOST, port)), Duration::from_millis(100)).ok()?;
    stream.set_nodelay(true).and(stream.set_read_timeout(Some(patience))).ok()?;
    Some(stream)
}

/// The next message. None when the connection is over, null when it is no JSON, as a ping is.
fn hear(socket: &mut WebSocket<TcpStream>) -> Option<Value> {
    let message = socket.read().ok()?;
    Some(serde_json::from_str(message.to_text().unwrap_or_default()).unwrap_or_default())
}

/// One GET. None when nobody is there, or when the answer is not JSON.
fn get_json(port: u16, path: &str) -> Option<Value> {
    let mut stream = dial(port, 2 * WAIT)?;
    stream.write_all(format!("GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://127.0.0.1\r\nConnection: close\r\n\r\n").as_bytes()).ok()?;
    let mut reply = String::new();
    stream.read_to_string(&mut reply).ok()?;
    serde_json::from_str(reply.split_once("\r\n\r\n")?.1).ok()
}

fn encoded(text: &str) -> String {
    text.bytes().map(|b| if b.is_ascii_alphanumeric() { char::from(b).to_string() } else { format!("%{b:02X}") }).collect()
}
