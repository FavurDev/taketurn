// The host's window. It shows what the host says and never decides anything.
import { feed, ask, given } from "/window/feed.js";
import { a, clock } from "/window/words.js";
import { demo } from "/window/demo.js";
import * as panel from "/window/panel.js";

const $ = (id) => document.getElementById(id);
const make = (tag, name, text) => {
  const one = document.createElement(tag);
  if (name) one.className = name;
  if (text !== undefined) one.textContent = text;
  return one;
};
const host = $("host");
const film = given.film ?? "";
const HOLD = film ? 400 : 180, CAUSE = 600, CROSSED = 6000;

const now = { attempt: null, status: { plugged: false, sees: [] }, about: {}, game: null, rules: [], fired: [], off: [], why: {},
  reads: [], values: {}, shown: {}, t: 0, actMs: null, readMs: null, rate: null, slow: false, wrote: null, wrong: null, lines: [], last: null };
let cards = [];

if (film) {
  document.body.classList.add("film");
  host.classList.add(...(film === "values" ? ["side", "values-view"] : film === "stack" ? ["strip", "stack"] : [film]));
  document.documentElement.style.zoom = given.scale ?? 2;
  document.title = `TakeTurn ${film}`;
  $("big").hidden = false;
}

// Words

const ms = (n) => (n === null || n === undefined ? "" : `${n < 10 ? n.toFixed(1) : Math.round(n)} ms`);
const saved = (s) => (s < 100 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);
const how = (path) => { const one = now.about[path] ?? now.about[path.replace(/\.\d+(?=\.|$)/g, "")]; return typeof one === "object" && one ? one : {}; };
const fractions = new Set(); // values that have shown a fraction keep their two places, so 1 never jumps in width beside 1.02
const shown = (path, value) => {
  const word = how(path).says?.[String(value)];
  if (word) return word;
  if (typeof value === "number") {
    if (!Number.isInteger(value)) fractions.add(path);
    const places = fractions.has(path) ? 2 : 0;
    return value.toLocaleString("en-US", { minimumFractionDigits: places, maximumFractionDigits: places });
  }
  if (value === null || value === undefined) return "none";
  if (Array.isArray(value)) return String(value.length);
  return typeof value === "object" ? "..." : typeof value === "boolean" ? (value ? "yes" : "no") : String(value);
};
const short = (path) => path.split(".").at(-1);
const isLow = (path, value) => typeof value === "number" && how(path).low !== undefined && value <= how(path).low;

// Rule cards

function build() {
  const box = $("rules");
  const open = new Set(cards.filter((one) => one.open).map((one) => one.text));
  cards = now.rules.map((rule, i) => {
    const at = make("article", "rule"), top = make("header"), n = make("span", "n"), cause = make("div", "cause"), line = make("code");
    at.tabIndex = film ? -1 : 0;
    at.dataset.i = i;
    at.style.setProperty("--i", i);
    top.append(make("h3", "", rule.text));
    const tag = make("span", "tag", "NEW");
    if (rule.new) top.append(tag);
    top.append(n);
    at.append(top);
    const why = make("p", "why-not");
    const card = { at, n, cause, tag, why, words: [], text: rule.text, open: open.has(rule.text), onAt: -1e9, offAt: 0, lit: false, value: null };
    if (rule.new) at.classList.add("new", "slide");
    if (rule.old) {
      const old = make("s", "", rule.old);
      at.append(old);
      setTimeout(() => old.remove(), CROSSED);
    }
    // Each value sits under the word it belongs to
    let from = 0;
    for (const found of rule.line.matchAll(/\bs\.([a-z_]\w*(?:\.\w+)*)/gi)) {
      line.append(rule.line.slice(from, found.index));
      const word = make("span", "w", found[0]), value = make("b");
      word.append(value);
      line.append(word);
      card.words.push({ path: found[1], value });
      from = found.index + found[0].length;
    }
    line.append(rule.line.slice(from));
    at.classList.toggle("bare", !card.words.length);
    at.append(line, cause, why);
    const body = make("pre", "", rule.code);
    body.hidden = true;
    at.append(body);
    const turn = (to) => { card.open = to; body.hidden = !to; line.hidden = to; at.setAttribute("aria-expanded", to); };
    turn(card.open || (rule.new && !film));
    if (rule.new && !card.open) setTimeout(turn, CROSSED, false);
    if (rule.new && !film) setTimeout(() => turn(open.has(rule.text)), CROSSED);
    at.setAttribute("role", "button");
    at.onclick = () => turn(!card.open);
    at.onkeydown = (event) => { if (event.key === "Enter") turn(!card.open); };
    return card;
  });
  box.replaceChildren(...cards.map((one) => one.at));
}

function light(lit) {
  const at = performance.now();
  cards.forEach((card, i) => {
    const on = lit.includes(i);
    if (on && !card.lit) { card.onAt = at; card.litFor = at; }
    if (!on && card.lit) card.offAt = at;
    card.lit = on;
  });
  paint();
}

function fire(line) {
  const i = now.rules.findIndex((one) => one.text === line.rule);
  if (i < 0) return;
  const card = cards[i];
  Object.assign(card, { onAt: performance.now(), value: line.value, action: null, ms: null });
  now.last = { i, value: line.value, ms: null, first: now.rules[i].new && !card.used };
  if (now.rules[i].new && !card.used) {
    card.used = true;
    card.tag.classList.add("used");
    if (now.wrote) { now.wrote.firstAt = performance.now(); say(`New rule used after ${Math.max(0, line.t - now.wrote.t).toFixed(1)} s`); }
  }
  paint();
}

function acted(line) {
  const i = now.rules.findIndex((one) => one.text === line.rule);
  now.actMs = line.actMs ?? now.actMs;
  if (i >= 0) {
    const card = cards[i];
    card.action ??= line.action;
    if (line.action !== "move") card.action = line.action;
    card.ms = line.actMs;
    if (now.last?.i === i) now.last.ms = line.actMs;
  }
  const cable = document.querySelector(".cable");
  if (!cable.classList.contains("run")) {
    cable.classList.add("run", "hot");
    setTimeout(() => cable.classList.remove("run"), 100);
  }
  clearTimeout(cable.cools);
  cable.cools = setTimeout(() => cable.classList.remove("hot"), 400);
  paint();
}

// The whole window. Drawn once a frame at most, and only when something changed.

let due = 0;
function paint() { due ||= requestAnimationFrame(() => { due = 0; draw(); }); }

function draw() {
  const at = performance.now(), { attempt, status } = now;
  const running = attempt && ["running", "replay"].includes(attempt.state);
  const lost = !status.plugged && !given.demo ? true : status.plugged === false;
  host.classList.toggle("loose", lost);
  $("game").textContent = now.game ?? "";
  let again = false;

  // Cards. A film can wait for its words to come to the script, and then bring the whole script forward
  if (given.script) { host.classList.toggle("one", now.t < given.script); host.classList.toggle("told", now.t >= given.script); }
  let top = -1;
  cards.forEach((card, i) => {
    const on = card.lit || at - card.onAt < HOLD;
    again ||= on && !card.lit;
    if (on && top < 0) top = i;
    card.shows = on;
  });
  cards.forEach((card, i) => {
    const on = film ? i === filmed(top, at) : card.shows, off = now.off.includes(i), reads = now.reads[i] ?? {};
    card.at.classList.toggle("on", on);
    card.at.classList.toggle("off", off);
    card.why.textContent = off ? `${now.why[card.text] ?? "It failed"}. Save a fix to try it again.` : "";
    card.n.textContent = off ? "off" : `used ${(now.fired[i] ?? 0).toLocaleString("en-US")}x`;
    for (const { path, value } of card.words) {
      const is = path in reads ? reads[path] : now.values[path];
      value.textContent = is === undefined || typeof is === "object" && is !== null && !Array.isArray(is) ? "" : shown(path, is);
      value.classList.toggle("why", card.value?.name === path);
      value.classList.toggle("low", !on && isLow(path, is));
    }
    const { value } = card, tells = value && at - card.onAt < CAUSE;
    card.cause.classList.toggle("show", !!tells);
    if (tells) {
      again = true;
      const change = value.was === null || value.was === undefined || value.was === value.now
        ? shown(value.name, value.now) : `${shown(value.name, value.was)} -> ${shown(value.name, value.now)}`;
      const words = [`${short(value.name)} ${change}`, card.action ?? "", ms(card.ms)];
      if (card.cause.dataset.words !== words.join("|")) {
        card.cause.dataset.words = words.join("|");
        card.cause.replaceChildren(...words.map((one) => make("span", "", one)));
      }
    }
    if (!film && card.lit && at - card.litFor > 400 && at - scrolled > 5000 && !seen(card.at)) card.at.scrollIntoView({ block: "nearest" });
  });

  drawAttempt(attempt, status, running);
  drawSpeed(at);
  drawValues();
  drawState(attempt, status, running);
  if (film) again = drawFilm(at, top, attempt, status) || again;
  if (again) paint();
}

let scrolled = -1e9;
for (const kind of ["wheel", "touchmove"]) $("rules").addEventListener(kind, () => { scrolled = performance.now(); }, { passive: true });
const seen = (one) => { const a = one.getBoundingClientRect(), b = $("rules").getBoundingClientRect(); return a.top >= b.top && a.bottom <= b.bottom; };

function drawAttempt(attempt, status, running) {
  const bar = document.querySelector(".attempt"), left = $("left"), right = $("right");
  const died = attempt && ["died", "crashed"].includes(attempt.state), won = attempt?.state === "won";
  bar.className = `attempt${died ? " bad" : won ? " won" : attempt?.state === "replay" ? " tape" : ""}`;
  left.className = "";
  right.className = "";
  $("clock").textContent = "";
  right.textContent = "";
  if (!attempt) { left.textContent = "NO ATTEMPT YET"; return; }
  if (attempt.state === "crashed") { left.textContent = attempt.crash?.step !== undefined ? `Crashed at step ${attempt.crash.step}. Saved as attempt ${attempt.n}.` : `Crashed. Saved as attempt ${attempt.n}.`; return; }
  if (died) { left.textContent = `Stopped by ${a(attempt.killedBy)} at ${clock(attempt.seconds)}`; return; }
  if (won) { left.textContent = `Won on attempt ${attempt.n}, in ${clock(attempt.seconds)}`; return; }
  const from = attempt.start && attempt.start.attempt;
  if (attempt.state === "replay") left.textContent = film ? "REPLAY" : `REPLAY of attempt ${attempt.n}`;
  else if (from && status.control === "script") { left.textContent = "AGENT'S SCRIPT PLAYING"; left.className = "mint"; }
  else left.textContent = film && running ? "AGENT'S SCRIPT PLAYING" : `ATTEMPT ${attempt.n}`;
  if (film && running) left.className = "mint";
  $("clock").textContent = film ? `ATTEMPT ${attempt.n}` : clock(running ? now.t : attempt.seconds);
  if (attempt.state === "replay") right.textContent = attempt.speed && attempt.speed !== 1 ? `${+(1 / attempt.speed).toFixed(1)}x slower` : "";
  else if (from) right.textContent = `FROM ATTEMPT ${from}`;
  else if (!attempt.best) right.textContent = "first try";
  else {
    const gap = (running ? now.t : attempt.seconds ?? 0) - attempt.best.seconds;
    right.replaceChildren(`best ${clock(attempt.best.seconds)} `, make("b", gap >= 0 && !attempt.best.won ? "ahead" : "", `${gap < 0 ? "-" : "+"}${Math.abs(gap).toFixed(1).padStart(4, "0")}`));
  }
}

function drawSpeed(at) {
  const { status, wrote } = now, act = $("acted"), left = $("wrote");
  const keys = status.acts === "keys", waiting = status.waiting;
  act.className = "";
  if (waiting !== null && waiting !== undefined) {
    const s = Math.max(0, Date.now() / 1000 - waiting);
    left.textContent = `An agent is writing a rule: ${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
    act.className = "old";
  } else left.textContent = wrote?.writeS ? `${saved(wrote.writeS)} to write this rule` : cards.length ? "Your agent's script" : "";
  act.textContent = now.actMs === null || now.actMs === undefined ? "" : keys ? `${ms(now.actMs)} to press the key` : wrote?.writeS || act.className ? `${ms(now.actMs)} to act on it` : `Acts in ${ms(now.actMs)}`;
  act.title = "From reading the game to the game's answer. The next frame comes up to 17 ms later.";
  const read = $("read");
  read.className = now.slow ? "late" : "";
  read.textContent = now.slow ? "this PC is slow now" : now.readMs ? `read in ${now.readMs < 0.1 ? now.readMs.toFixed(2) : now.readMs.toFixed(1)} ms${now.rate ? `, ${now.rate} a second` : ""}` : "";
}

function drawValues() {
  const box = $("values"), names = Object.keys(now.values);
  if (box.dataset.names !== names.join()) {
    box.dataset.names = names.join();
    box.replaceChildren(...names.map((name) => {
      const one = make("div"), label = make("span");
      label.append(make("bdi", "", name));
      label.title = name;
      one.append(label, make("b"));
      return one;
    }));
  }
  names.forEach((name, i) => {
    const one = box.children[i], text = shown(name, now.values[name]);
    one.lastChild.textContent = text;
    one.className = [text.length > 6 && "long", isLow(name, now.values[name]) && "low"].filter(Boolean).join(" ");
  });
}

// What the window says when there is more to say than the rules

function drawState(attempt, status, running) {
  const command = (text) => make("code", "", text);
  let full = null, over = null;
  if (status.refused) full = [`${status.refused} wants to connect.`, "If you know this address, run:", command(`taketurn-host allow ${status.refused}`)];
  else if (status.permission) full = ["Chrome is asking if the game may reach this computer.", "Choose Allow in the game's window."];
  else if (!status.plugged && status.lost) over = ["The game stopped answering.", "If it froze or closed, run:", command("taketurn-host open")];
  else if (!status.plugged) full = ["No game plugged in.", "Open one with:", command("taketurn-host open <address>")];
  else if (document.body.classList.contains("live")) full = null;
  else if (!cards.length && running) full = ["No rules yet.", "The first one you save starts playing at once."];
  else if (!cards.length) full = [`Connected. I can see: ${status.sees.join(", ")}.`, "Ask your agent to: beat it, find what breaks, or tell you which level is too hard."];
  if (!full && !over) {
    if (status.minimized) over = ["Your game is minimized, so it stopped.", "Bring it back to go on."];
    else if (status.control === "person") over = ["You have control.", "Press Run to hand it back."];
    else if (status.control === "tape" && attempt?.start) {
      const left = attempt.start.at - now.t;
      over = [`PLAYING A RECORDING of attempt ${attempt.start.attempt}.`, left <= 3 ? `Agent takes over in ${Math.max(1, Math.ceil(left))}` : ""];
    } else if (status.paused) over = ["Paused.", ""];
    else if (status.held) over = ["World stopped.", "Your agent can still change a rule. To go on, run:", command("taketurn-host hold off")];
  }
  const key = JSON.stringify([full ?? over, !!over], (_, one) => (one instanceof Node ? one.textContent : one));
  if (host.dataset.state !== key) {
    host.dataset.state = key;
    host.querySelectorAll(".state, .over").forEach((one) => one.remove());
    if (full || over) {
      const [head, ...rest] = full ?? over, box = make("div", full ? "state" : "over");
      box.append(make("h2", "", head), ...rest.map((one) => (one instanceof Node ? one : make("p", "", one))).filter((one) => one.textContent));
      if (full) $("rules").replaceChildren(box);
      else $("rules").before(box);
      say(head);
    } else if (!$("rules").children.length) $("rules").replaceChildren(...cards.map((one) => one.at));
  }
  if (!full && cards.length && !$("rules").contains(cards[0].at)) $("rules").replaceChildren(...cards.map((one) => one.at));
  drawWriting(status);

  const log = $("log"), wrong = now.wrong ?? status.error, lines = now.lines.slice(-3).map((one) => make("div", one.bad ? "bad" : "", one.text));
  if (wrong && !wrong.half) {
    lines.splice(0, 9, make("div", "bad", `${wrong.line ? `Line ${wrong.line}: ` : ""}${wrong.error}`), make("div", "", "The last good script is still playing."));
  }
  log.classList.toggle("wrong", !!wrong && !wrong.half);
  log.replaceChildren(...lines);

  const tape = attempt?.state === "replay", run = $("run");
  run.textContent = tape ? "Stop" : status.playing && !status.paused ? "Pause" : "Run";
  run.disabled = !status.plugged;
  $("reset").disabled = tape || !status.plugged;
  const keep = $("keep"), trying = attempt?.trying;
  keep.disabled = tape || !status.plugged;
  keep.setAttribute("aria-pressed", !!(trying && status.playing));
  keep.textContent = trying && status.playing ? `Trying: ${trying.n}${trying.of ? ` of ${trying.of}` : ""}` : "Keep trying";
  for (const one of document.querySelectorAll("[data-acts]")) {
    const on = one.dataset.acts === status.acts;
    one.setAttribute("aria-checked", on);
    one.tabIndex = on ? 0 : -1;
    one.disabled = tape || !status.plugged || one.dataset.acts !== "driver" && status.keys === false;
  }
}

function drawWriting(status) {
  const box = $("rules"), old = box.querySelector(".writing");
  if (!status.writing) { old?.remove(); return; }
  if (old) return;
  const card = make("article", "rule writing");
  card.append(make("h3", "", "Writing..."), make("pre", "", status.writing === true ? "" : status.writing));
  box.append(card);
}

// The views for a recording

const film_ = { i: -1, at: -1e9 };
function filmed(top, at) {
  // A lit rule stays 400 ms at least, so the big text never changes more than 2.5 times a second
  if (top >= 0 && top !== film_.i && at - film_.at >= HOLD) Object.assign(film_, { i: top, at });
  return top < 0 && at - film_.at >= HOLD ? -1 : film_.i;
}

function limit(i, path) {
  const found = new RegExp(`${path.replaceAll(".", "\\.")}\\s*(<=?|>=?)\\s*(\\d+(?:\\.\\d+)?)`).exec(now.rules[i]?.code ?? "")
    ?? new RegExp(`${short(path)}\\s*(<=?|>=?)\\s*(\\d+(?:\\.\\d+)?)`).exec(now.rules[i]?.code ?? "");
  return found ? `${found[1][0] === "<" ? "under" : "over"} ${found[2]}` : "";
}

function drawFilm(at, top, attempt, status) {
  const box = $("big"), i = filmed(top, at), rule = now.rules[i];
  const value = i >= 0 ? cards[i].value : null, plain = rule && !/^if /.test(rule.line);
  if (value && !plain) film_.value = { ...value, i, ms: cards[i].ms };
  else if (film_.value && i === film_.value.i) film_.value.ms = cards[i]?.ms ?? film_.value.ms;
  const ended = attempt && ["died", "won", "crashed"].includes(attempt.state) && attempt;
  const is = film_.value, parts = [];
  const number = (text, low) => make("b", `is${low ? " low" : ""}${/^[\d.,-]+$/.test(text) ? "" : " word"}`, text);
  const named = is && (how(is.name).label ?? short(is.name));
  let said = null, edge = "plain";
  if (status.control === "person") said = ["You have control", "", ""];
  else if (ended) edge = ended.state === "won" ? "won" : "bad", said = [ended.state === "won" ? `Won on attempt ${ended.n}` : `Stopped by ${a(ended.killedBy)}`, `${(ended.seconds ?? 0).toFixed(1)} s`, ""];
  else if (status.held) edge = "bad", said = ["World stopped", "", ""];
  else if (status.paused) said = ["Paused", "", ""];
  else if (status.control === "tape" && attempt?.start) said = [`Attempt ${attempt.start.attempt}, from its recording`, String(Math.max(1, Math.ceil(attempt.start.at - now.t))), "Agent takes over"];
  // The numbers the game marks, live, each always in its own place. The first one with something to say is the number to watch
  const rows = Object.entries(now.shown), none = ([path, value]) => value === null || how(path).says?.[String(value)] === "--";
  const watch = rows.find((one) => !none(one));
  if (["strip", "stack", "plates"].includes(film)) {
    const card = make("div", `card ${said ? edge : i >= 0 ? "on" : ""}`), who = make("div", "who");
    const tape = status.control === "tape";
    who.append(make("span", tape ? "of" : "mint", tape ? "PLAYING A RECORDING" : attempt?.state === "replay" ? "REPLAY" : said && !ended ? "" : "AGENT'S SCRIPT PLAYING"), make("span", "of", attempt ? `attempt ${attempt.n}` : ""));
    card.append(who, make("h3", "", said ? said[0] : (rule ?? now.rules[film_.i])?.text ?? ""));
    const row = make("div", "row");
    if (said) row.append(number(said[1], false), make("span", "are", said[2]));
    else if (watch && (film !== "strip" || !(i === is?.i && typeof is.now === "number"))) row.append(number(shown(...watch), isLow(...watch)), make("span", "are", how(watch[0]).label ?? short(watch[0])));
    else if (is) {
      const words = make("span", "are");
      words.append(make("div", "", [named, film === "strip" && limit(is.i, is.name)].filter(Boolean).join(", ")), make("div", "ms", is.ms ? `reacted in ${ms(is.ms)}` : ""));
      row.append(number(shown(is.name, is.now), isLow(is.name, is.now)), words);
    }
    parts.push(card, row, make("div", "try", attempt ? `ATTEMPT ${attempt.n}` : ""));
    if (film === "plates") {
      const lit = host.querySelector(".lit") ?? host.appendChild(make("div", "lit"));
      lit.textContent = said ? said[0] : (rule ?? now.rules[film_.i])?.text ?? "";
    }
  } else {
    if (said) parts.push(number(said[1] || said[0], ended?.state === "died"), make("span", "are", said[1] ? said[2] || said[0] : ""));
    else {
      for (const [path, value] of rows.length || !is ? rows : [[is.name, is.now]]) {
        const row = make("div", `live${none([path, value]) ? " none" : ""}`);
        row.append(number(none([path, value]) ? "--" : shown(path, value), isLow(path, value)), make("span", "are", how(path).label ?? short(path)));
        parts.push(row);
      }
    }
  }
  const key = parts.map((one) => one.outerHTML).join("");
  if (box.dataset.key !== key) {
    box.dataset.key = key;
    box.replaceChildren(...parts);
    const head = box.querySelector(".card h3");
    for (const size of [62, 56, 50]) {
      if (!head) break;
      head.style.fontSize = `${size}px`;
      if (head.offsetHeight <= size * 2 + 4) break;
    }
  }
  return at - film_.at < HOLD;
}

// Messages from the host

const LINES = {
  rule: fire, action: acted, lit: (line) => light(line.rules),
  "bad save": (line) => { now.wrong = line; },
  error: (line) => note(`${line.rule}: ${line.error}`, true),
  off: (line) => { now.why[line.rule] = line.error; note(`off: ${line.rule}`, true); },
  "slow reads": () => note("this PC is slow now", true),
  note: (line) => note(line.text),
  log: (line) => note(line.text),
  plugged: (line) => note(line.on ? "plugged in again" : "the game stopped answering", !line.on),
  acts: (line) => note(`Using ${line.acts}.`),
  hold: (line) => { if (!line.on && line.seconds) note(`World stopped for ${line.seconds} s`); },
};
function note(text, bad = false) { now.lines = [...now.lines.slice(-5), { text, bad }]; if (bad) say(text); paint(); }
let spoken = "";
function say(text) { if (text !== spoken) { spoken = text; $("say").textContent = text; } }

const takes = {
  hello(message) { now.game = message.game; now.about = message.about ?? {}; if (!message.game) Object.assign(now, { attempt: null, rules: [], reads: [], values: {}, lines: [], wrong: null }), build(); },
  status(message) { now.status = message; now.game = message.name ?? now.game; if (message.about) now.about = message.about; if (!message.error) now.wrong = null; if ("slowReads" in message) now.slow = message.slowReads; },
  attempt(message) {
    const was = now.attempt;
    now.attempt = message;
    if (was?.n !== message.n || message.state === "running") Object.assign(now, { t: message.state === "running" ? 0 : now.t, fired: [], off: [] });
    if (!was || was.n !== message.n || !now.lines.length) now.lines = (message.before ?? []).map(ending).concat(now.lines.filter((one) => one.keep)).slice(-6);
    if (["died", "won", "crashed", "stopped"].includes(message.state) && !message.old) {
      light([]);
      note(ending({ ...message, result: message.state }).text);
      if (message.state === "won") { host.classList.add("sweep"); setTimeout(() => host.classList.remove("sweep"), 900); }
      say(ending({ ...message, result: message.state }).text);
    } else if (message.state === "running") say(`Attempt ${message.n} started`);
  },
  script(message) {
    now.rules = message.rules;
    now.wrong = null;
    film_.value = null;
    now.wrote = "loadMs" in message && message.version ? { writeS: message.writeS, t: message.t ?? now.t } : null;
    build();
    if (message.changed?.length) { note(`script saved, ${message.changed.length} ${message.changed.length === 1 ? "rule" : "rules"} changed`); say(`New rule: ${message.changed[0]}`); }
  },
  tick(message) {
    for (const key of ["t", "fired", "off", "reads", "values", "shown"]) now[key] = message[key] ?? {};
    now.readMs = message.readMs ?? now.readMs;
    now.slow = message.slowReads;
    now.rate = message.readsASecond ?? now.rate;
    if (now.actMs === null) now.actMs = message.actMs;
  },
  line(message) { LINES[message.kind]?.(message); },
};
if (!film) Object.assign(takes, panel.takes, { said(message) { panel.takes.said(message); if (message.text && !message.old) say(message.text); } });
panel.telling((error) => note(error, true));
const ending = (one) => ({ text: `${one.n} ${one.result === "won" ? "won" : one.result === "died" ? `stopped by ${a(one.killedBy)}` : one.result} ${one.result === "won" ? "in" : "at"} ${clock(one.seconds)}`, bad: false });
const take = (message) => { takes[message.type]?.(message); paint(); };

// Buttons

const press = async (command, args = {}) => {
  const answer = await ask(command, args);
  if (!answer.ok) note(answer.error, true);
};
const runs = () => {
  const { attempt, status } = now;
  if (attempt?.state === "replay") return press("stop");
  if (status.playing && status.paused) return press("resume");
  return press(status.playing ? "pause" : "run", status.playing ? {} : { live: true });
};
$("run").onclick = runs;
$("reset").onclick = () => press("reset");
$("keep").onclick = () => (now.attempt?.trying && now.status.playing ? press("stop") : press("run", { keep: true }));
$("acts").onclick = (event) => { const to = event.target.dataset.acts; if (to) press("acts", { acts: to }); };
$("acts").onkeydown = (event) => {
  const way = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[event.key];
  if (!way) return;
  event.preventDefault();
  const all = [...document.querySelectorAll("[data-acts]")].filter((one) => !one.disabled);
  const to = all[(all.indexOf(event.target) + way + all.length) % all.length];
  to.focus();
  press("acts", { acts: to.dataset.acts });
};
addEventListener("keydown", (event) => {
  if (event.key !== " " || film) return;
  if (event.target.closest?.(".controls") && event.target.id !== "run") return;
  event.preventDefault();
  if (!$("run").disabled) runs();
});
setInterval(() => { if (now.status.waiting) paint(); }, 250);

if (given.demo) { $("demo").hidden = false; document.title = `TakeTurn demo ${given.demo}`; demo(given.demo, take); }
else feed(take, () => { now.status = { plugged: false, sees: [] }; paint(); });
paint();
