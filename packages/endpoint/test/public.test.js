// A page on a public address, where Chrome asks first. What Chrome really does is in ../PROMPT-TEST.md.
import { afterEach, expect, test } from "vitest";
import { connectTakeTurn, openPage, sleep, StubHost, until } from "./stub.js";
import { TinyGame } from "./tiny-game.js";

let page, host;
const start = async (setup = {}, game = new TinyGame()) => {
  host = await new StubHost(setup).start();
  page = openPage({ ...setup, ports: setup.ports?.(host) ?? { 47800: host } });
  return connectTakeTurn(game.options());
};
const tries = () => host.asks.map((ask) => ask.try);

afterEach(async () => {
  await host.replace();
  page.close();
  const everything = JSON.stringify([page.lines, page.asked, page.title]);
  expect(everything).not.toContain("stub-token");
});

const PUBLIC = "https://game.example/?taketurn=1";
const LINE = "TakeTurn: Chrome is asking if this page may reach your computer. Choose Allow.";
/** Chrome holds the first ask until allow() is called. resume: the waiting ask goes on by itself. */
function prompt({ resume }) {
  const permission = { state: "prompt" };
  let signal = "none given", go;
  globalThis.navigator.permissions = { query: async ({ name }) => { expect(name).toBe("loopback-network"); return permission; } };
  return {
    get signal() { return signal; },
    port: (url, options) => {
      if (permission.state === "granted") { page.ports[47800] = host; return globalThis.fetch(url, options); }
      signal = options.signal;
      return new Promise((yes) => { go = () => yes(globalThis.fetch(url, options)); });
    },
    allow() {
      permission.state = "granted";
      page.ports[47800] = host;
      permission.onchange?.();
      if (resume) go();
    },
  };
}

for (const resume of [true, false]) {
  test(`public page: the ask waits for Chrome's prompt, is never canceled, and ${resume ? "goes on after Allow" : "is sent once more if it stays stuck"}`, async () => {
    let chrome;
    const connection = await start({ address: PUBLIC, ports: () => ({ 47800: (...args) => (chrome ??= prompt({ resume })).port(...args) }) });
    chrome ??= prompt({ resume });
    await sleep(3700);
    expect(page.lines).toEqual([]);
    await sleep(3000);
    expect(page.lines).toEqual([LINE]);
    expect([page.asked.length, chrome.signal]).toEqual([1, null]);
    chrome.allow();
    await until(() => connection.connected);
    await sleep(5300);
    expect([page.lines, tries()]).toEqual([[LINE], ["1"]]);
  });
}

test("public page: a socket that opens late is Chrome's prompt, not a failed try", async () => {
  const connection = await start({ address: PUBLIC, register: ["late token", "ok"] });
  await until(() => connection.connected, 15000);
  expect(host.asks.map((ask) => [ask.try, ask.waiting])).toEqual([["1", undefined], ["1", "prompt"]]);
  expect(page.lines).toEqual([LINE]);
});

test("public page: a late socket that then registers is simply connected", async () => {
  const connection = await start({ address: PUBLIC, register: ["late"] });
  await until(() => connection.connected, 15000);
  await sleep(300);
  expect([connection.connected, tries()]).toEqual([true, ["1"]]);
});

test("a page on this computer does not wait more than 5 s for a socket to open", async () => {
  const connection = await start({ register: ["late", "ok"] });
  await until(() => connection.connected);
  expect(tries()).toEqual(["1", "2"]);
  expect(page.lines).toEqual([]);
});
