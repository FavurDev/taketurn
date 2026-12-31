// The panel of a game that brings a package: its colors, its widgets, the agent's call and its last line.
// The host sends checked data and names from fixed lists. Every text goes in as text, so nothing here can be markup.
import { ask } from "/window/feed.js";

const $ = (id) => document.getElementById(id);
const make = (tag, name = "", text) => {
  const one = document.createElement(tag);
  one.className = name;
  if (text !== undefined) one.textContent = text;
  return one;
};
const draw = (tag, about = {}) => {
  const one = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(about)) one.setAttribute(name, value);
  return one;
};
const number = (value) => (typeof value === "number" ? value.toLocaleString("en-US", { maximumFractionDigits: 1 }) : "--");
const share = (value, most) => Math.min(1, Math.max(0, most ? (value ?? 0) / most : 0));
const still = matchMedia("(prefers-reduced-motion: reduce)");

// The look

const TOKENS = { ink: ["--ink"], panel: ["--panel"], text: ["--text"], muted: ["--muted"], accent: ["--signal"], alarm: ["--play"], onAccent: ["--on-signal"] };
const wash = (color, part) => `color-mix(in srgb, ${color} ${part}%, transparent)`;

export function wear(look) {
  const { style } = document.documentElement, { body } = document;
  for (const [name, all] of Object.entries(TOKENS)) for (const one of all) look ? style.setProperty(one, look.colors[name]) : style.removeProperty(one);
  const more = look && { "--line": `color-mix(in srgb, ${look.colors.muted} 28%, ${look.colors.panel})`, "--edge": `color-mix(in srgb, ${look.colors.muted} 62%, ${look.colors.panel})`,
    "--signal-wash": wash(look.colors.accent, 14), "--play-wash": wash(look.colors.alarm, 14) };
  for (const name of ["--line", "--edge", "--signal-wash", "--play-wash"]) more ? style.setProperty(name, more[name]) : style.removeProperty(name);
  for (const [key, usual] of [["face", "plain"], ["corner", "round"]]) look ? (body.dataset[key] = look[key] ?? usual) : delete body.dataset[key];
  const [r, g, b] = look ? [1, 3, 5].map((i) => parseInt(look.colors.ink.slice(i, i + 2), 16)) : [0, 0, 0];
  body.classList.toggle("bright", 0.3 * r + 0.59 * g + 0.11 * b > 128);
  backdrop(look?.backdrop ?? "plain", look?.colors);
  letters(look?.fonts ?? {});
}

/** The fonts that the game brought. Chrome checks each one first. Without one that it refuses, the look keeps its face. */
let worn = [];
function letters(fonts) {
  for (const one of worn) document.fonts.delete(one);
  const { dataset } = document.body, now = [];
  worn = now;
  delete dataset.own;
  delete dataset.refused;
  for (const [name, data] of Object.entries(fonts)) {
    const one = new FontFace(`game ${name}`, Uint8Array.from(atob(data), (letter) => letter.charCodeAt(0)), { weight: "1 1000", stretch: "50% 200%" }); // so Chrome makes no bold of its own
    now.push(one);
    document.fonts.add(one);
    const said = (key) => { if (worn === now) dataset[key] = `${dataset[key] ?? ""} ${name}`.trim(); };
    one.loaded.then(() => said("own"), () => { document.fonts.delete(one); said("refused"); });
  }
}

// What drifts behind the window. It says nothing, so it is faint, and stands still for who asked for less motion

const KINDS = { snow: [70, 0.5, 1], petals: [26, 0.5, 1], embers: [48, -0.7, 1], stars: [90, 0, 0.6], clouds: [9, 0, 0.6], eyes: [16, 0, 1], waves: [0, 0, 1], grid: [0, 0, 1] };
let drift = 0;
function backdrop(kind, colors) {
  const board = $("back"), q = board.getContext("2d");
  cancelAnimationFrame(drift);
  board.hidden = !(kind in KINDS);
  if (board.hidden) return;
  const [many, fall, busy] = KINDS[kind], some = Array.from({ length: many }, (_, i) => ({ x: (i * 0.618034) % 1, y: (i * 0.754878) % 1, size: 0.35 + ((i * 0.3247) % 1) * 0.65, turn: i }));
  let was = -1e9;
  const paint = (now) => {
    drift = requestAnimationFrame(paint);
    if (now - was < 40) return;
    was = now;
    const wide = board.clientWidth, high = board.clientHeight, t = still.matches ? 0 : now / 1000;
    if (board.width !== wide || board.height !== high) Object.assign(board, { width: wide, height: high });
    q.clearRect(0, 0, wide, high);
    q.fillStyle = q.strokeStyle = colors.accent;
    if (kind === "grid") {
      q.globalAlpha = 0.09;
      for (let x = (t * 6) % 28; x < wide; x += 28) q.fillRect(x, 0, 1, high);
      for (let y = 0; y < high; y += 28) q.fillRect(0, y, wide, 1);
    }
    if (kind === "waves") for (let row = 0; row < 7; row++) {
      q.globalAlpha = 0.05 + row * 0.012;
      q.beginPath();
      for (let x = 0; x <= wide + 12; x += 12) q.lineTo(x, high * (0.4 + row * 0.1) + Math.sin(x / 70 + t * (0.5 + row * 0.1) + row) * 12);
      q.lineTo(wide, high); q.lineTo(0, high); q.fill();
    }
    for (const one of some) {
      const y = (((one.y + t * fall * 0.035 * (0.5 + one.size)) % 1) + 1) % 1, x = (((one.x + (kind === "clouds" ? t * 0.004 : Math.sin(t * 0.4 + one.turn) * 0.02)) % 1) + 1) % 1;
      q.save();
      q.translate(x * wide, y * high);
      q.globalAlpha = 0.3 * one.size * busy;
      q.fillStyle = kind === "embers" && one.turn % 3 ? colors.alarm : colors.accent;
      q.beginPath();
      if (kind === "petals") { q.rotate(t * 0.5 + one.turn); q.ellipse(0, 0, 11 * one.size, 5 * one.size, 0, 0, 7); }
      else if (kind === "clouds") { q.globalAlpha = 0.07; for (const [dx, dy, r] of [[0, 0, 46], [42, 8, 34], [-40, 10, 30]]) q.ellipse(dx, dy, r * 1.5 * one.size, r * one.size, 0, 0, 7); }
      else if (kind === "eyes") {
        const open = Math.sin(t * 0.9 + one.turn * 1.7) > -0.92 ? 1 : 0.1;
        q.ellipse(0, 0, 13 * one.size, 8 * one.size * open, 0, 0, 7); q.fill();
        q.globalAlpha = 0.8; q.fillStyle = colors.ink; q.beginPath(); q.arc(Math.sin(t * 0.6 + one.turn) * 5 * one.size, 0, 4 * one.size * open, 0, 7);
      } else q.arc(0, 0, (kind === "stars" ? 1.5 + Math.sin(t * 2 + one.turn) * 0.5 : 2.6) * one.size, 0, 7);
      q.fill();
      q.restore();
    }
  };
  drift = requestAnimationFrame(paint);
}

// The widgets. Each makes its parts once, and answers a function that shows a new value

const TURN = 2 * Math.PI * 42;
const arc = (name) => draw("circle", { class: name, cx: 50, cy: 50, r: 42, pathLength: 100 });
const line = (box, name) => box.appendChild(make("b", name));
const fill = (box) => { const bar = box.appendChild(make("div", "bar-of")), inside = bar.appendChild(make("i")); return (part) => { inside.style.width = `${part * 100}%`; }; };
const said = (one) => one.text ?? number(one.value);

const WIDGETS = {
  clock(box) {
    const time = line(box, "huge"), bar = fill(box);
    return (one) => { time.textContent = one.text ?? (one.value === undefined ? "--" : one.value >= 60 ? `${Math.floor(one.value / 60)}:${String(Math.floor(one.value % 60)).padStart(2, "0")}` : one.value.toFixed(1)); bar(one.max && !one.text ? share(one.value, one.max) : 0); };
  },
  number(box) {
    const is = line(box, "huge"), unit = box.appendChild(make("small", "unit"));
    return (one) => { is.textContent = said(one); unit.textContent = one.text ? "" : one.unit ?? ""; };
  },
  meter(box) {
    const is = line(box, "beside"), bar = fill(box);
    return (one) => { is.textContent = said(one); bar(share(one.value, one.max ?? 100)); };
  },
  pips(box) {
    const row = box.appendChild(make("div", "pips"));
    return (one) => {
      const most = Math.min(12, Math.max(0, Math.round(one.max ?? one.value ?? 0)));
      if (row.children.length !== most) row.replaceChildren(...Array.from({ length: most }, () => make("i")));
      [...row.children].forEach((pip, i) => pip.classList.toggle("on", i < (one.value ?? 0)));
      row.setAttribute("aria-label", `${number(one.value)} of ${most}`);
    };
  },
  dial(box) {
    const round = draw("svg", { viewBox: "0 0 100 100", class: "dial" }), on = arc("on"), is = make("b", "in-dial");
    round.append(arc("off"), on);
    box.append(round, is);
    return (one) => { on.style.strokeDasharray = `${share(one.value, one.max ?? 100) * 75} 100`; is.textContent = `${said(one)}${one.text ? "" : one.unit ?? ""}`; };
  },
  words(box) {
    const is = line(box, "huge word");
    return (one) => { if (is.textContent !== one.text) { is.textContent = one.text ?? "--"; is.classList.remove("new"); void is.offsetWidth; is.classList.add("new"); } };
  },
  standings(box) {
    const table = box.appendChild(make("ol", "standings"));
    return (one) => {
      table.replaceChildren(...one.rows.map((row) => {
        const at = make("li", [row.me && "me", row.rival && "rival"].filter(Boolean).join(" ")), bar = make("i");
        bar.style.width = `${share(row.score, one.max) * 100}%`;
        at.append(bar, make("span", "place", String(row.place)), make("span", "owner", row.name), ...(row.rival ? [make("em", "", "rival")] : row.me ? [make("em", "", "us")] : []), make("b", "", number(row.score)));
        return at;
      }));
    };
  },
  bars(box) {
    const table = box.appendChild(make("div", "bars"));
    return (one) => table.replaceChildren(...one.rows.map((row) => {
      const at = make("div"), bar = make("div", "bar-of"), inside = make("i");
      inside.style.width = `${share(row.value, one.max) * 100}%`;
      bar.append(inside);
      at.append(make("span", "", row.label), bar, make("b", "", number(row.value)));
      return at;
    }));
  },
  track(box) {
    const rail = box.appendChild(make("div", "track")), marks = rail.appendChild(make("div")), dot = rail.appendChild(make("i"));
    return (one) => {
      const key = JSON.stringify(one.marks);
      if (rail.dataset.marks !== key) {
        rail.dataset.marks = key;
        marks.replaceChildren(...one.marks.map((mark) => { const at = make("span", "", mark.label); at.style.left = `${mark.at * 100}%`; return at; }));
      }
      dot.hidden = one.at === null;
      dot.style.left = `${(one.at ?? 0) * 100}%`;
      dot.title = said(one);
    };
  },
  map(box) {
    const round = box.appendChild(draw("svg", { viewBox: "-1.06 -1.06 2.12 2.12", class: "map" })), dots = draw("g");
    round.append(...[1, 0.66, 0.33].map((r) => draw("circle", { class: "ring", r })), dots, draw("circle", { class: "us", r: 0.06 }));
    const SIZE = { dot: 0.03, foe: 0.045, gift: 0.05, ring: 0.09, big: 0.14 };
    return (one) => dots.replaceChildren(...one.dots.map(([cx, cy, as]) => draw("circle", { class: as, cx, cy, r: SIZE[as] ?? 0.03 })));
  },
  trail(box) {
    const is = line(box, "beside"), chart = box.appendChild(draw("svg", { viewBox: "0 0 200 48", preserveAspectRatio: "none", class: "trail" })), under = draw("path", { class: "under" }), over = draw("path", { class: "over" });
    chart.append(under, over);
    const seen = [];
    return (one) => {
      is.textContent = said(one);
      if (typeof one.value !== "number") return;
      seen.push(one.value);
      if (seen.length > 200) seen.shift();
      const low = Math.min(...seen), high = Math.max(...seen), points = seen.map((value, i) => `${(i / Math.max(1, seen.length - 1)) * 200} ${44 - ((value - low) / (high - low || 1)) * 38}`);
      over.setAttribute("d", `M${points.join("L")}`);
      under.setAttribute("d", `M0 48L${points.join("L")}L200 48Z`);
    };
  },
};

let shows = [];
function widgets(message) {
  const box = $("widgets"), key = JSON.stringify(message.widgets.map(({ kind, label, wide }) => [kind, label, wide]));
  $("show-title").textContent = message.title;
  if (box.dataset.key !== key) {
    box.dataset.key = key;
    shows = message.widgets.map(({ kind, label, wide }) => {
      const at = make("section", `widget w-${kind}${wide ? " wide" : ""}`);
      if (label) at.append(make("h4", "", label));
      return { at, show: WIDGETS[kind]?.(at) ?? (() => {}) };
    });
    box.replaceChildren(...shows.map(({ at }) => at));
  }
  message.widgets.forEach((one, i) => { shows[i].at.classList.toggle("low", !!one.isLow); shows[i].show(one); });
}

// The agent's call, and what it says

const HEAD = { open: "My call", right: "Called it", wrong: "Not this time", told: "My call, and what happened" };
function call(message) {
  const box = $("mine");
  box.hidden = !message.text;
  if (box.hidden) return;
  box.className = `mine ${message.state}`;
  const head = make("h4", "", HEAD[message.state] ?? HEAD.open), score = message.of ? make("span", "", `${message.right} of ${message.of} right`) : null;
  if (score) head.append(score);
  box.replaceChildren(head, make("p", "", message.text), ...(message.how ? [make("small", "", message.how)] : message.until ? [make("small", "", message.until)] : []));
}

function speak(id, text, tone = "") {
  const box = $(id);
  box.hidden = !text;
  box.className = `${id} ${tone}`;
  box.textContent = text ?? "";
}

// A game's own tools run only after the player says yes, here or at a terminal

function asks(message) {
  const box = $("asks");
  box.hidden = !message.asks;
  if (box.hidden) return box.replaceChildren();
  const yes = make("button", "", "Allow them"), no = make("button", "", "Not now");
  yes.onclick = async () => { const answer = await ask("trust", { sha256: message.sha256 }); if (!answer.ok) box.append(make("small", "", answer.error)); };
  no.onclick = () => { box.hidden = true; reveal(); };
  const row = make("div", "row");
  row.append(no, yes);
  box.replaceChildren(make("h4", "", `${message.name} ${message.version}: may its tools run?`), make("p", "", message.asks), make("small", "", message.has.join(", ")), row);
}

// How it is told: the player's own choice

const LANGUAGES = ["English", "Spanish", "Portuguese", "French", "German", "Italian", "Polish", "Turkish", "Hindi", "Indonesian", "Japanese", "Korean", "Chinese"];
function commentary(message) {
  for (const one of document.querySelectorAll("[data-style]")) one.setAttribute("aria-checked", one.dataset.style === message.style);
  document.body.dataset.telling = message.style;
  const list = $("language"), all = LANGUAGES.includes(message.language) ? LANGUAGES : [message.language, ...LANGUAGES];
  if (list.length !== all.length) list.replaceChildren(...all.map((one) => new Option(one)));
  list.value = message.language;
}

export function telling(say) {
  const set = async (args) => { const answer = await ask("commentary", args); if (!answer.ok) say(answer.error); };
  $("telling").onclick = (event) => { const to = event.target.dataset.style; if (to) set({ style: to }); };
  $("language").onchange = (event) => set({ language: event.target.value });
}

/** A game with no panel shows this part only while the agent has something to say. */
const reveal = () => { const { classList } = document.body; $("show").hidden = !classList.contains("paneled") && !classList.contains("live") && $("mine").hidden && $("last").hidden && $("asks").hidden; };

let fades = 0;
export const takes = {
  look(message) { const { body } = document; body.classList.toggle("themed", !!message.look); body.classList.toggle("paneled", !!message.panel); body.classList.toggle("live", !!message.live); reveal(); wear(message.look); },
  panel: widgets,
  tools(message) { asks(message); reveal(); },
  call(message) { call(message); reveal(); },
  said(message) { speak("last", message.text); reveal(); },
  moment(message) {
    speak("news", message.text, message.tone);
    clearTimeout(fades);
    fades = setTimeout(() => $("news").classList.add("old"), 5000);
  },
  commentary,
};
