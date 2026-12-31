import { expect, test } from "vitest";
import { level, places, spans } from "../src/taketurn_host/window/display.js";

const taps = (...at) => at.map((t) => [t, t + 20]);

test("a key with a word on it is as wide as SPACE, and no two caps meet", () => {
  const word = (...all) => all.map((one) => [one.toLowerCase(), one]), of = (options) => places(options).map(([, name, left, top, kind]) => [name, left, top, kind || ""]);
  expect(of({ extra: word("SHIFT", "ENTER") })).toEqual(expect.arrayContaining([["SHIFT", 208, 0, "wide"], ["ENTER", 342, 0, "wide"]]));
  expect(of({ extra: word("J", "K") })).toEqual(expect.arrayContaining([["J", 208, 0, ""], ["K", 274, 0, ""]]));
  for (const options of [{ extra: word("SHIFT", "E", "Q", "ENTER") }, { move: false, extra: word("SPACE", "SHIFT", "ENTER", "ESC", "Q") }]) {
    const caps = of(options).map(([, left, top, kind]) => [left, left + (kind === "wide" ? 132 : 64), top]);
    for (const [i, [left, right, top]] of caps.entries()) {
      expect(right).toBeLessThanOrEqual(488);
      for (const [l, r, t] of caps.slice(i + 1)) expect(t !== top || r <= left || l >= right).toBe(true);
    }
  }
  expect(of({ move: false, extra: word("SPACE", "SHIFT", "ENTER", "ESC", "Q") })).toHaveLength(7);
});

test("a game with a map of its keys shows those keys and no others", () => {
  const word = (...all) => all.map((one) => [one, { "mouse.left": "LMB" }[one] ?? one.toUpperCase()]);
  expect(places({ keys: word("left", "right", "space", "down") })).toEqual([
    ["left", "\u2191", 0, 66, "to-left"], ["down", "\u2191", 66, 66, "to-down"], ["right", "\u2191", 132, 66, "to-right"], ["space", "SPACE", 208, 66, "wide"]]);
  expect(places({ keys: word("a", "d") }).map(([, name, left]) => [name, left])).toEqual([["A", 0], ["D", 66]]);
  expect(places({ keys: word("space", "enter") }).map(([, name, left]) => [name, left])).toEqual([["SPACE", 0], ["ENTER", 134]]);
  for (const keys of [["up", "down", "left", "right", "a", "s", "space", "mouse.left"], ["w", "a", "s", "d", "shift", "e", "space", "mouse.left"]]) {
    const caps = places({ keys: word(...keys) }).map(([, , left, top, kind]) => [left, left + (kind === "wide" ? 132 : 64), top]);
    expect(caps).toHaveLength(8);
    for (const [i, [left, right, top]] of caps.entries()) {
      expect(right).toBeLessThanOrEqual(488);
      for (const [l, r, t] of caps.slice(i + 1)) expect(t !== top || r <= left || l >= right).toBe(true);
    }
  }
});

test("a tap is seen for 80 ms, then it fades", () => {
  const shown = spans(taps(0));
  expect(shown).toEqual([[0, 80]]);
  expect([level(shown, 79), level(shown, 115), level(shown, 127.5), level(shown, 140)]).toEqual([1, 1, 0.5, 0]);
});

test("a cap pressed again while it fades never blinks", () => {
  expect(spans(taps(0, 130))).toEqual([[0, 210]]);
  const live = (t) => level(spans([[0, 500], [517, 900]].filter(([down]) => down <= t)), t); // let go for one step
  for (let t = 0; t < 900; t++) expect(live(t)).toBe(1);
});

test("a cap starts three lit spans a second at most, seen live as well as afterwards", () => {
  const all = taps(...Array.from({ length: 40 }, (_, i) => i * 150));
  const lit = (t) => level(spans(all.filter(([down]) => down <= t)), t) === 1; // only what has happened by then
  const starts = [];
  for (let t = 0; t < 6000; t++) if (lit(t) && (t === 0 || !lit(t - 1))) starts.push(t);
  for (const one of starts) expect(starts.filter((t) => t >= one && t < one + 1000).length).toBeLessThanOrEqual(3);
  for (const [down] of all) expect(lit(down)).toBe(true);
});
