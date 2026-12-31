// The keys and the mouse. What is lit is worked out from the actions and the time alone, so a replay, a track
// and the live window all light the same cap at the same moment.

export const TAP = 80, FADE = 60, KEEP = 35, SPANS = 3, SECOND = 1000;

/** Presses of one control, in ms, as [down, up]. up is Infinity while it is held. Answers what a viewer is shown. */
export function spans(presses) {
  const shown = [], rises = [];
  for (const [down, up] of presses) {
    const last = shown.at(-1), end = Math.max(up, down + TAP);
    if (!last || down > last[1]) rises.push(down);
    // Pressed again while it still fades: it stays lit, and never blinks
    if (last && down <= last[1] + FADE) last[1] = Math.max(last[1], end);
    else shown.push([down, end]);
    // The third in a second stays lit until that second is over, so a fourth press joins it and nothing flashes
    const now = shown.at(-1), first = rises.at(-SPANS);
    if (rises.at(-1) - first < SECOND) now[1] = Math.max(now[1], first + SECOND);
  }
  return shown;
}

/** 1 is lit, 0 is not, and between them it fades. For the first two frames of the fade it keeps its light, so a key let go for one step never blinks. */
export function level(shown, t) {
  for (let i = shown.length - 1; i >= 0; i--) {
    const [down, end] = shown[i];
    if (t < down) continue;
    return Math.min(1, Math.max(0, (end + FADE - t) / (FADE - KEEP)));
  }
  return 0;
}

const ROW = 66; // 64, and 2 px between caps
/** The game's own keys, side by side from `left`, each with its class. A key with a word on it, such as SHIFT, is as wide as SPACE. What does not fit before `right` is left over. */
function row(extra, left, right, top) {
  const caps = [];
  for (const [control, word] of extra) {
    const wide = word.length > 1;
    if (left + (wide ? 132 : 64) > right) break;
    caps.push([control, word, left, top, wide ? "wide" : ""]);
    left += wide ? 134 : 66;
  }
  return caps;
}

const HANDS = [["left", "up", "down", "right"], ["a", "w", "s", "d"]];
/** Only the game's own keys: the ones to move with as they lie on a keyboard, then SPACE, then the others. An arrow is the font's arrow up, turned by its class. */
function own(keys) {
  const words = new Map(keys), hand = HANDS.find((four) => four.some((one) => words.has(one))) ?? [], [left, up, down, right] = hand;
  const flat = !words.has(up) && !words.has(down), low = flat ? [left, right].filter((one) => words.has(one)) : [left, down, right];
  const caps = low.map((one, i) => [one, i * 66, ROW]);
  if (!flat) caps.push([up, hand === HANDS[0] ? 66 : 48, 0]);
  const from = low.length && low.length * 66 + 10, mouse = [["mouse.left", 356], ["mouse.right", 422]].filter(([one]) => words.has(one));
  const rest = keys.filter(([one]) => !hand.includes(one) && !one.startsWith("mouse.")).sort(([a], [b]) => (b === "space") - (a === "space"));
  const below = row(rest, from, mouse.length ? 354 : 486, ROW);
  return [
    ...caps.filter(([one]) => words.has(one)).map(([one, x, y]) => (hand === HANDS[0] ? [one, "\u2191", x, y, `to-${one}`] : [one, words.get(one), x, y])),
    ...below, ...row(rest.slice(below.length), from, 486, 0), ...mouse.map(([one, x]) => [one, words.get(one), x, ROW, "button"]),
  ];
}

/** Where each cap sits: its control, its word, left, top and class. W stands a little to the left of S, as on a real keyboard.
 * keys: the game's own, and then no others. */
export function places({ move = true, extra = [], keys } = {}) {
  if (keys) return own(keys);
  const mouse = [["mouse.left", "LMB", 356, ROW, "button"], ["mouse.right", "RMB", 422, ROW, "button"]];
  if (!move) { // No hero to move: the game's own keys beside the mouse, and the rest above them
    const below = row(extra, 0, 354, ROW);
    return [...below, ...row(extra.slice(below.length), 0, 486, 0), ...mouse];
  }
  const caps = [["w", "W", 48, 0], ["a", "A", 0, ROW], ["s", "S", 66, ROW], ["d", "D", 132, ROW]];
  return [...caps, ["space", "SPACE", 208, ROW, "wide"], ...row(extra, 208, 486, 0), ...mouse];
}

export class Display {
  constructor(at, options) {
    this.at = at;
    this.presses = new Map();
    this.caps = new Map();
    at.replaceChildren(...places(options).map(([control, word, left, top, name = ""]) => {
      const cap = document.createElement("b");
      cap.className = `cap ${name}`;
      cap.textContent = cap.dataset.word = word;
      Object.assign(cap.style, { left: `${left}px`, top: `${top}px` });
      this.caps.set(control, cap);
      return cap;
    }));
  }

  press(control, down, t) {
    const list = this.presses.get(control) ?? this.presses.set(control, []).get(control), last = list.at(-1);
    if (down) { if (!last || last[1] !== Infinity) list.push([t, Infinity]); }
    else if (last?.[1] === Infinity) last[1] = t;
    if (list.length > 40) list.splice(0, 20);
  }

  clear(t) { for (const control of this.presses.keys()) this.press(control, false, t); }

  /** Draw it as it is at t. Answers true while something still moves. */
  draw(t) {
    let moves = false;
    for (const [control, cap] of this.caps) {
      const lit = level(spans(this.presses.get(control) ?? []), t);
      cap.style.setProperty("--lit", lit);
      moves ||= lit > 0;
    }
    return moves;
  }
}
