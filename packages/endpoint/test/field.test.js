// taketurn-platform.js and taketurn-field.js, for a game with no network. What both share is tested in the first. The whole way through a browser is in packages/host/tests/test_field.py.
import { readFileSync } from "node:fs";
import vm from "node:vm";
import { afterEach, expect, test } from "vitest";
import { buildField, buildPlatform } from "../build.js";
import { connectTakeTurn } from "../taketurn-platform.js";
import { until } from "./stub.js";

const PREFIX = "taketurn/field/1 ", lines = [];
let runs = 0, let_ = null;
const open = (more = {}) => {
  lines.length = runs = 0;
  const link = connectTakeTurn({
    name: "Tiny", on: true, say: (line) => lines.push(line), state: () => ({ runs }),
    actions: {
      plant: { args: { plot: "integer" }, run: async ({ plot }) => { runs++; await let_; return { plot }; } },
      fails: { run: () => { throw "Not now"; } },
    }, ...more,
  });
  link.ready?.();
  return link;
};
const said = () => lines.map((line) => JSON.parse(line.slice(PREFIX.length)));
const ask = (link, id, name, args = {}, more = {}) =>
  link.take(PREFIX + JSON.stringify({ page: said()[0].page, id, method: "tools/call", params: { name, arguments: args }, ...more }));
const answers = (id) => said().filter((one) => one.id === id && one.answer).map((one) => one.answer.result ?? one.answer.error);
afterEach(() => { let_ = null; });

const text = (file) => readFileSync(new URL(`../${file}`, import.meta.url), "utf8").replaceAll("\r\n", "\n");

test("the shipped files are the built sources, in ASCII, and call no network", async () => {
  for (const [file, build] of [["taketurn-field.js", buildField], ["taketurn-platform.js", buildPlatform]]) {
    expect(text(file)).toBe(await build());
    expect(text(file)).toMatch(/^[\x00-\x7f]*$/);
    expect(text(file)).not.toMatch(/WebSocket|fetch\(|XMLHttpRequest|\bimport\b/);
  }
});

test("the platform's file names nothing of a browser, and plays where there is only JavaScript", async () => {
  const code = text("taketurn-platform.js");
  expect(code).not.toMatch(/\b(location|document|window|globalThis|self|navigator|(set|clear)(Timeout|Interval)|addEventListener|URLSearchParams|TextEncoder)\b/);
  const lines = [], bare = vm.createContext({ console: { log: (line) => lines.push(line) } });
  const connect = vm.runInContext(`(() => { ${code.replace(/export\{(\w+) as connectTakeTurn\}/, "return $1")} })()`, bare);
  const link = connect({ name: "Tiny", on: true, state: () => ({ plot: "\u00e9" }), actions: { fails: { run: () => { throw "Not now"; } } } });
  link.look("", true);
  const { page } = JSON.parse(lines[0].slice(PREFIX.length));
  ["get_state", "describe", "fails", "reset", "reload"].forEach((name, n) =>
    link.look(PREFIX + JSON.stringify({ page, id: n + 1, method: "tools/call", params: { name, arguments: {} } }), true));
  await until(() => lines.some((line) => line.includes('"id":5,"answer"')));
  const answer = (id) => JSON.parse(lines.find((line) => line.includes(`"id":${id},"answer"`)).slice(PREFIX.length)).answer;
  expect(answer(1).result.structuredContent).toEqual({ plot: "\u00e9", crash: null });
  expect(answer(2).result.structuredContent.tools).toEqual({});
  expect(answer(3).result.structuredContent).toEqual({ error: "Not now" });
  expect([answer(4).error.code, answer(5).error.code]).toEqual([-32601, -32601]);
});

test("a game's own reset is there, and an answer that is too long is refused", async () => {
  let resets = 0;
  const link = open({ tools: { reset: { run: () => { resets++; } } }, state: () => ({ long: "\u20ac".repeat(320000) }) });
  ask(link, 1, "reset"), ask(link, 2, "get_state");
  await until(() => answers(2).length);
  expect(resets).toBe(1);
  expect(answers(2)[0].structuredContent.error).toMatch(/The limit is 900 KB/);
});

test("it does nothing until an agent is to play", () => {
  expect(open({ on: undefined }).take).toBeUndefined();
  expect(lines).toEqual([]);
});

test("ready, then got at once, and the answer after it", async () => {
  const link = open();
  expect(said()).toEqual([{ page: expect.stringMatching(/^[a-z0-9]{8,64}$/), event: "ready" }]);
  expect(ask(link, 1, "get_state")).toBe(true);
  expect(said()[1]).toEqual({ page: said()[0].page, id: 1, got: true });
  await until(() => answers(1).length);
  expect(answers(1)[0].structuredContent).toEqual({ runs: 0, crash: null });
});

test("the same action twice runs once, while it runs and after it, and both hear the same", async () => {
  const link = open();
  let go;
  let_ = new Promise((yes) => { go = yes; });
  ask(link, 1, "plant", { plot: 3 }, { once: true });
  ask(link, 1, "plant", { plot: 3 }, { once: true });
  go();
  await until(() => answers(1).length === 2);
  ask(link, 1, "plant", { plot: 3 }, { once: true });
  await until(() => answers(1).length === 3);
  expect(answers(1).map((one) => one.structuredContent)).toEqual([{ plot: 3 }, { plot: 3 }, { plot: 3 }]);
  expect(runs).toBe(1);
  ask(link, 2, "plant", { plot: 3 }, { once: true });
  await until(() => answers(2).length);
  expect(runs).toBe(2);
});

test("nothing happens for another page load, for half a request, or for what somebody types", async () => {
  const link = open(), whole = PREFIX + JSON.stringify({ page: said()[0].page, id: 1, method: "tools/call", params: { name: "plant", arguments: { plot: 1 } } });
  expect(link.take(whole.replace(said()[0].page, "anotherpage"))).toBe(true);
  expect([link.take(whole.slice(0, -4)), link.take("hello"), link.take(""), link.take(`${PREFIX}null`)]).toEqual([false, false, false, false]);
  await new Promise((go) => setTimeout(go, 20));
  expect([runs, lines.length]).toEqual([0, 1]);
});

test("a refusal and a wrong name answer as over a socket, and the next one works", async () => {
  const link = open();
  ask(link, 1, "fails"), ask(link, 2, "no_such"), ask(link, 3, "get_state");
  await until(() => answers(3).length);
  expect(answers(1)[0]).toMatchObject({ isError: true, structuredContent: { error: "Not now" } });
  expect(answers(2)[0].code).toBe(-32601);
});

test("look, for a platform that makes the field: ready again until somebody asks, where the focus is, and when to empty it", async () => {
  const link = open({ ready: undefined });
  lines.length = 0;
  const now = Date.now;
  try {
    let clock = 5000;
    Date.now = () => clock;
    expect([link.look("", false), link.look("", false)]).toEqual([false, false]);
    expect(said().map(({ page, ...one }) => one)).toEqual([{ event: "ready", focus: false }]);
    link.look("", true);
    clock += 1000;
    link.look("", true);
    expect(said().slice(1).map(({ page, ...one }) => one)).toEqual([{ event: "focus", on: true }, { event: "ready", focus: true }]);
    const request = (id) => PREFIX + JSON.stringify({ page: said()[0].page, id, once: true, method: "tools/call", params: { name: "plant", arguments: { plot: id } } });
    expect(link.look(request(1).slice(0, -3), true)).toBe(false); // half of it, so far
    expect(link.look(request(1).slice(0, -3) + request(1), true)).toBe(true); // it came again after the half
    expect(link.look(request(1) + request(2), true)).toBe(true); // not emptied in time
    expect(link.look("what somebody typed", true)).toBe(true);
    clock += 9000;
    link.look("", true);
    await until(() => answers(2).length);
    expect(runs).toBe(2);
    expect(said().filter((one) => one.event === "ready")).toHaveLength(2);
  } finally { Date.now = now; }
});
