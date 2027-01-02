// Sample data for each state of the window: taketurn-host demo <state>. Every number here is made up, and the window says DEMO.

const card = (text, line, more = {}) => ({ text, line, code: `    ${line}\n        ...`, ...more });
const RULES = [
  card("When health is low, get a health pack", "if s.player.health < 40 and s.packs:"),
  card("When danger is close, dash away from it", "if s.boss.hitsIn < 0.35 and s.player.dashReady:"),
  card("When the weak spot is open, hit it", "if s.boss.open:"),
  card("Otherwise, keep moving", "do.move(around(s.player, s.boss, keep=13))"),
];
const NEW = [RULES[0], { ...RULES[1], new: true, old: "if s.boss.hitsIn < 0.20:",
  code: "    if s.boss.hitsIn < 0.35 and s.player.dashReady:\n        return do.dash(away(s.player, s.boss))" }, ...RULES.slice(2)];
const READS = [{ "player.health": 35, packs: 2 }, { "boss.hitsIn": 0.62, "player.dashReady": true }, { "boss.open": false }, { "player.x": 4.2, "boss.x": 0 }];
const BEFORE = [{ n: 10, result: "died", seconds: 29.2, killedBy: "stomp" }, { n: 11, result: "died", seconds: 35.5, killedBy: "ring" }];
const ABOUT = { "boss.hitsIn": { low: 0.5, show: true, label: "attack in", says: { 99: "--" } }, "player.health": { low: 40, show: true } };

const status = (more = {}) => ({ type: "status", plugged: true, name: "Colossus", about: ABOUT, sees: ["player", "boss", "packs"], acts: "driver",
  keys: true, playing: true, control: "script", ...more });
const attempt = (more = {}) => ({ type: "attempt", n: 12, state: "running", best: { n: 11, seconds: 35.5, won: false }, before: BEFORE, ...more });
const script = (rules = RULES, more = {}) => ({ type: "script", rules, state: "playing", ...more });
const tick = (more = {}) => ({ type: "tick", t: 41.8, readMs: 0.3, readsASecond: 120, actMs: 1.1, slowReads: false, fired: [14, 31, 6, 409], off: [], reads: READS,
  values: { "player.health": 35, "boss.hitsIn": 0.62, packs: 2, "boss.health": 240 }, shown: { "boss.hitsIn": 0.62, "player.health": 35 }, ...more });
const fires = [{ type: "line", kind: "rule", t: 41.8, rule: RULES[0].text, value: { name: "player.health", was: 41, now: 35 } },
  { type: "line", kind: "lit", t: 41.8, rules: [0] }, { type: "line", kind: "action", t: 41.8, rule: RULES[0].text, action: "move", actMs: 1.1 }];
const play = [status(), script(), attempt(), tick()];
const stopped = (more) => [status({ playing: false }), script(), attempt(), tick(), attempt(more)];

const STATES = {
  "no-game": [{ type: "status", plugged: false, sees: [] }],
  permission: [{ type: "status", plugged: false, permission: true, name: "Colossus", sees: [] }],
  "no-script": [status({ playing: false })],
  "no-rules": [status(), script([]), attempt({ best: null, before: [], n: 1 }), tick({ t: 3.2, fired: [], reads: [], values: {}, actMs: null })],
  running: [...play, ...fires],
  "new-rule": [...play, script(NEW, { version: 5, writeS: 38, loadMs: 12, changed: [NEW[1].text], t: 41.8 }), tick({ fired: [14, 0, 6, 409] })],
  writing: [...play, status({ writing: "@rule(\"When a ring is near, dash through\")\ndef ring(s):\n    if s.rings and", waiting: Date.now() / 1000 - 31 }), ...fires],
  dead: stopped({ state: "died", seconds: 41.8, killedBy: "ring" }),
  won: stopped({ state: "won", seconds: 184.2 }),
  paused: [...play, status({ paused: true })],
  held: [...play, status({ held: true })],
  replay: [...play, attempt({ state: "replay", speed: 0.25 }), ...fires],
  recording: [status({ control: "tape" }), script(), attempt({ n: 13, start: { attempt: 12, at: 45 }, best: null }), tick({ t: 42.6 })],
  "hand-over": [status(), script(), attempt({ n: 13, start: { attempt: 12, at: 45 }, best: null }), tick({ t: 45.4 }), ...fires],
  person: [...play, status({ control: "person" })],
  refused: [{ type: "status", plugged: false, sees: [], refused: "https://games.example" }],
  unplugged: [...play, status({ plugged: false, lost: true })],
  minimized: [...play, status({ minimized: true })],
  "bad-script": [...play, status({ error: { line: 14, error: "missing )" } }), ...fires],
  crashed: [status({ playing: false }), script(), attempt({ n: 14 }), tick({ t: 25 }), attempt({ n: 14, state: "crashed", seconds: 25.05, crash: { step: 1503 } })],
  "error-rule": [...play, tick({ off: [2] }), { type: "line", kind: "off", rule: RULES[2].text, error: "Failed 60 times in a row" }],
  trying: [status(), script(), attempt({ trying: { n: 4, of: 20 } }), tick(), ...fires],
};

// The film views that show saved runs have one state each: open --film list,loss,log --demo
const press = (t, control, rule, name, now) => ({ type: "pressed", t, control, action: "", rule: RULES[rule].text, value: name && { name, was: null, now } });
const RUNS = [status(),
  { type: "list", playing: 12, runs: [...BEFORE, { n: 9, result: "stopped", seconds: 4.1 }, { n: 13, result: "won", seconds: 66.4 }].sort((a, b) => a.n - b.n).filter((one) => one.n < 12) }, tick({ t: 18.4 }),
  { type: "loss", n: 11, result: "died", killedBy: "ring", seconds: 35.5, step: 2130, rule: RULES[1].text, value: { name: "boss.hitsIn", was: 1.2, now: 0.34 } },
  press(36.2, "right", 3, "player.x", 4.2), press(37.0, "space", 1, "boss.hitsIn", 0.31), press(38.4, "mouse.left", 2, "boss.open", true),
  press(39.1, "up", 3, "player.x", -7.5), press(40.6, "space", 1, "boss.hitsIn", 0.28), press(41.2, "left", 0, "player.health", 35)];

export function demo(name, take) {
  for (const message of name === "runs" ? RUNS : STATES[name] ?? STATES.running) take(message);
  if (STATES[name]?.some((one) => one.kind === "lit")) setInterval(() => fires.forEach(take), 400);
}
