// The film views of a saved run: the list of runs, why one ended, and each key beside its rule.
// The host reads them from the run's own files. This page only draws.
import { feed, given } from "/window/feed.js";
import { demo } from "/window/demo.js";
import { a, clock, short } from "/window/words.js";

const view = document.getElementById("view"), kind = given.film.replace("-tall", ""), tall = given.film !== kind;
document.title = `TakeTurn ${given.film}`;
document.documentElement.style.zoom = given.scale ?? 2;
view.className = `${kind} ${tall ? "tall" : ""}`;

const make = (tag, name, ...inside) => {
  const one = document.createElement(tag);
  if (name) one.className = name;
  one.append(...inside);
  return one;
};
const HOLD = 400; // ms. Big words change this often at most
const ROWS = kind === "list" ? 6 : tall ? 4 : 7;
const CAPS = { space: "SPACE", "mouse.left": "LMB", "mouse.right": "RMB" };
const now = { about: {}, runs: [], playing: null, t: 0, loss: null, rows: [], coming: [], at: -1e9 };

const how = (path) => { const one = now.about[path] ?? now.about[path.replace(/\.\d+(?=\.|$)/g, "")]; return typeof one === "object" && one ? one : {}; };
/** The value a rule read: its number or word, and its name. Nothing when the rule reads nothing. */
function read(value) {
  if (!value) return "";
  const { name, now: is } = value, word = how(name).says?.[String(is)];
  const text = word ?? (typeof is === "number" ? is.toLocaleString("en-US", { maximumFractionDigits: 2 })
    : typeof is === "boolean" ? (is ? "yes" : "no") : is === null ? "none" : Array.isArray(is) ? String(is.length) : typeof is === "object" ? "" : String(is));
  return text && make("div", "read", make("b", text.length > 5 ? "long" : "", text), make("span", "", how(name).label ?? short(name)));
}
const ended = (one) => (one.result === "won" ? "won" : one.result === "died" ? `stopped by ${a(one.killedBy)}` : one.result);

const draw = {
  list() {
    const { runs, playing, t } = now, all = runs.some((one) => one.n === playing) || playing === null ? runs : [...runs, { n: playing, seconds: 0 }];
    const last = playing === null ? all.length : all.findIndex((one) => one.n === playing) + 1;
    const shown = all.slice(Math.max(0, last - ROWS), Math.max(last, ROWS)), long = Math.max(1, t, ...shown.map((one) => one.seconds));
    return make("ol", "", ...shown.map((one) => {
      const on = one.n === playing, seconds = on ? t : one.seconds;
      const row = make("li", on ? "now" : one.result === "won" ? "won" : "", make("b", "num", String(one.n)), make("span", "", on ? "playing" : ended(one)), make("b", "", clock(seconds)));
      row.style.setProperty("--long", `${(seconds / long) * 100}%`);
      return row;
    }));
  },
  loss() {
    const one = now.loss;
    if (!one) return "";
    const words = one.result === "won" ? "Won" : one.result === "died" ? `Stopped by ${a(one.killedBy)}` : one.result === "crashed" ? "The game crashed" : "Stopped early";
    return make("section", "",
      make("div", "top", make("span", "", `Run ${one.n}`), make("b", "", `${clock(one.seconds)} step ${one.step.toLocaleString("en-US")}`)),
      make("h1", one.result === "won" ? "won" : "", words),
      make("div", "rule", make("p", "", one.rule ?? "No rule was lit"), read(one.value)));
  },
  log() {
    return make("ol", "", ...now.rows.slice(-ROWS).map((one) => {
      const key = one.key ?? one.control, cap = CAPS[key] ?? (key ?? one.action).toUpperCase();
      return make("li", `${one.now ? "now" : ""} ${one.fresh ? "new" : ""}`, make("kbd", cap.length > 1 ? "word" : "", cap), make("p", "", one.rule ?? ""), read(one.value));
    }));
  },
};

let due = 0, said = "";
function paint() {
  due ||= requestAnimationFrame((at) => {
    due = 0;
    if (now.coming.length) {
      if (at - now.at >= HOLD) { // presses that come close together come in together, and the last one is lit
        now.rows = [...now.rows.map((one) => ({ ...one, now: false, fresh: false })), ...now.coming.map((one, i, all) => ({ ...one, now: i === all.length - 1, fresh: true }))].slice(-ROWS * 2);
        Object.assign(now, { coming: [], at });
      } else paint();
    }
    const one = draw[kind](), key = one.outerHTML ?? "";
    if (key !== said) { said = key; view.replaceChildren(one); fit(); }
  });
}

/** What ended it stays on one line, as big as it can be. */
function fit() {
  const head = view.querySelector("h1");
  for (let size = 104; head && head.scrollWidth > head.clientWidth && size > 48; size -= 4) head.style.fontSize = `${size}px`;
}

const takes = {
  hello(one) { now.about = one.about ?? {}; },
  status(one) { if (one.about) now.about = one.about; },
  list(one) { if (one.playing !== null && one.playing !== now.playing) now.t = 0; Object.assign(now, { runs: one.runs, playing: one.playing }); },
  loss(one) { now.loss = one; },
  attempt(one) { if (["running", "replay"].includes(one.state) && !one.old) Object.assign(now, { rows: [], coming: [], at: -1e9 }); },
  tick(one) { now.t = one.t; },
  pressed(one) { if (one.rule) now.coming.push(one); },
};
const take = (message) => { takes[message.type]?.(message); paint(); };
if (given.demo) demo(given.demo, take);
else feed(take);
document.fonts.ready.then(paint);
