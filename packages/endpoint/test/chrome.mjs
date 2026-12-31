// The endpoint in real Chrome, against the stub host on the real port. Run by hand: it opens windows.
//   node packages/endpoint/test/chrome.mjs [chrome.exe] [seconds of play, 60]
// It opens its own Chrome with a throwaway profile, and stops only that Chrome. Nobody clicks Allow: CDP grants it.
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { sleep, StubHost, until } from "./stub.js";

const [chrome = "C:/Program Files/Google/Chrome/Application/chrome.exe", seconds = "60"] = process.argv.slice(2);
const file = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
let failed = 0;
const check = (what, ok, saw) => {
  if (!ok) failed++;
  console.log(`${ok ? "pass" : "FAIL"}  ${what}: ${typeof saw === "string" ? saw : JSON.stringify(saw)}`);
};

// A page with the tiny game on it, drawn on real frames.
const PAGE = `<!doctype html><title>Tiny Game</title><canvas id=c></canvas><script type="module">
import { connectTakeTurn } from "/taketurn-endpoint.js";
import { TinyGame } from "/tiny-game.js";
const throwAt = Number(new URLSearchParams(location.search).get("throwAt") ?? 1e9);
const game = (window.game = new TinyGame({ throwAt, last: 1e9 })), pen = c.getContext("2d");
const connection = (window.connection = connectTakeTurn(game.options()));
window.inDraw = () => game.readInDraw;
function frame() {
  requestAnimationFrame(frame);
  if (!connection.connected && game.move.x) game.input("move", [0, 0]);
  game.tick();
  game.drawing = true; pen.clearRect(0, 0, 300, 150); pen.fillRect(game.hero.x % 300, 60, 20, 20); game.drawing = false;
}
frame();
</script>`;
const files = {
  "/": ["text/html", () => PAGE],
  "/taketurn-endpoint.js": ["text/javascript", () => file("../taketurn-endpoint.js")],
  "/tiny-game.js": ["text/javascript", () => file("tiny-game.js")],
};
const site = createServer((request, response) => {
  const [type, body] = files[request.url.split("?")[0]] ?? [];
  response.writeHead(type ? 200 : 404, { "content-type": type ?? "text/plain" }).end(body?.());
});
await new Promise((go) => site.listen(0, "127.0.0.1", go));
const home = `http://localhost:${site.address().port}/`;

class Tab {
  constructor(url) {
    Object.assign(this, { url, n: 0, waiting: new Map(), events: [] });
  }
  async open() {
    this.ws = new WebSocket(this.url);
    this.ws.onmessage = ({ data }) => {
      const message = JSON.parse(data);
      if (message.id) this.waiting.get(message.id)(message);
      else this.events.push(message);
    };
    await new Promise((go) => { this.ws.onopen = go; });
    return this;
  }
  send(method, params = {}) {
    const id = ++this.n;
    this.ws.send(JSON.stringify({ id, method, params }));
    return new Promise((go, no) => this.waiting.set(id, (m) => (m.error ? no(new Error(`${method}: ${m.error.message}`)) : go(m.result))));
  }
  async js(expression) {
    const { result, exceptionDetails } = await this.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
    return result.value;
  }
  async go(url) {
    this.events = [];
    await this.send("Page.navigate", { url });
    await sleep(1000);
  }
  of(method) { return this.events.filter((event) => event.method === method).map((event) => event.params); }
  lines() { return this.of("Runtime.consoleAPICalled").map(({ args }) => args[0].value); }
}

const profile = mkdtempSync(join(tmpdir(), "tt-endpoint-"));
const browser = spawn(chrome, [`--user-data-dir=${profile}`, "--remote-debugging-port=0", "--no-first-run", "--no-default-browser-check",
  "--window-size=900,700", "--window-position=60,60", "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
  "--disable-features=CalculateNativeWinOcclusion", "about:blank"], { stdio: "ignore" });
let host;
try {
  const portFile = join(profile, "DevToolsActivePort");
  await until(() => existsSync(portFile) && readFileSync(portFile, "utf8").trim(), 20000);
  const api = (path) => fetch(`http://127.0.0.1:${readFileSync(portFile, "utf8").split("\n")[0]}${path}`).then((r) => r.json());
  const { Browser, webSocketDebuggerUrl } = await api("/json/version");
  console.log(Browser);
  const whole = await new Tab(webSocketDebuggerUrl).open();
  const tab = await new Tab((await api("/json")).find((target) => target.type === "page").webSocketDebuggerUrl).open();
  for (const domain of ["Page", "Network", "Runtime"]) await tab.send(`${domain}.enable`);

  // 1. Without the word
  host = await new StubHost().start(47800);
  await tab.go(home);
  await sleep(4000);
  const asked = () => tab.of("Network.requestWillBeSent").map(({ request }) => request.url.replace(home, "/"));
  check("no taketurn=1, 5 s: requests", asked().filter((url) => url !== "/favicon.ico").join() === "/,/taketurn-endpoint.js,/tiny-game.js", asked());
  check("no taketurn=1, 5 s: sockets and asks at the host", !tab.of("Network.webSocketCreated").length && !host.asks.length, [tab.of("Network.webSocketCreated").length, host.asks.length]);

  // 2. A page on this computer
  await tab.go(`${home}?taketurn=1`);
  await until(() => host.live);
  check("localhost connects on try 1, with no prompt line", host.asks[0].try === "1" && !tab.lines().length, { asks: host.asks.length, origin: home });
  const times = [], seen = new Map();
  let same = 0, reads = 0;
  await host.get("move", { x: 1, z: 0 });
  for (const stop = Date.now() + Number(seconds) * 1000; Date.now() < stop; reads++) {
    const start = performance.now(), answer = await host.call("get_state"), words = answer.result.content[0].text;
    times.push(performance.now() - start);
    const { step } = JSON.parse(words);
    if (seen.has(step)) same += seen.get(step) === words ? 1 : NaN;
    seen.set(step, words);
    if (reads % 120 === 0) await host.get("move", { x: (reads / 120) % 2 ? -1 : 1, z: 0 });
    while (performance.now() - start < 8.3) await new Promise(setImmediate);
  }
  await sleep(300);
  const out = tab.of("Network.webSocketFrameSent").map(({ response }) => JSON.parse(response.payloadData));
  const into = tab.of("Network.webSocketFrameReceived").map(({ response }) => JSON.parse(response.payloadData)).filter((m) => m.method);
  check(`socket log of ${seconds} s of play: every message from the page answers an id`,
    out[0].method === "taketurn/register" && out.length === into.length + 1 && out.slice(1).every((m, n) => m.id === into[n].id && !m.method),
    { asked: into.length, answered: out.length - 1, register: 1, others: out.slice(1).filter((m) => m.method).length });
  check("two reads in one step are the same", same > 0, { reads, steps: seen.size, pairsThatMatched: same });
  check("no read inside the draw", (await tab.js("inDraw()")) === 0, "0");
  times.sort((a, b) => a - b);
  const part = (p) => Number(times[Math.floor(times.length * p)].toFixed(2));
  console.log(`      read times, light game, Node stub to Chrome: middle ${part(0.5)}, 95% ${part(0.95)}, 99% ${part(0.99)}, slowest ${times.at(-1).toFixed(2)} ms`);
  const page = host.asks[0].page;

  // The same read with Chrome's network log off, at the same pace
  await tab.send("Network.disable");
  const quiet = [];
  while (quiet.length < 3000) {
    const start = performance.now();
    await host.call("get_state");
    quiet.push(performance.now() - start);
    while (performance.now() - start < 8.3) await new Promise(setImmediate);
  }
  await tab.send("Network.enable");
  quiet.sort((a, b) => a - b);
  console.log(`      the same with the network log off, 3000 reads: middle ${quiet[1500].toFixed(2)}, 95% ${quiet[2850].toFixed(2)}, 99% ${quiet[2970].toFixed(2)}, slowest ${quiet.at(-1).toFixed(2)} ms`);

  // 3. The host goes and comes back
  const step = (await host.get("get_state")).step;
  await host.stop();
  await sleep(1000);
  const still = await tab.js("[connection.connected, game.step, game.move.x]");
  check("host gone: the game plays on and the hero stops", !still[0] && still[1] > step && still[2] === 0, still);
  host = await new StubHost().start(47800);
  await until(() => host.live);
  check("a new host joins the same run", host.asks[0].page === page && (await host.get("get_state")).step > still[1], { page: "same", try: host.asks[0].try });

  // 4. reload
  host.live = undefined;
  const loads = tab.of("Page.loadEventFired").length;
  host.write(host.sockets.at(-1), { jsonrpc: "2.0", id: 900, method: "tools/call", params: { name: "reload" } });
  await until(() => host.live);
  check("reload brings the page back with a new page id", tab.of("Page.loadEventFired").length > loads && host.asks.at(-1).page !== page, { asks: host.asks.length });

  // 5. A throw on step 300, in the page's own frame
  host.live = undefined;
  await tab.go(`${home}?taketurn=1&throwAt=300`);
  await until(() => host.live);
  await until(() => tab.of("Runtime.exceptionThrown").length, 15000);
  const { crash, step: at } = await host.get("get_state");
  check("a throw on step 300", crash?.step === 300 && at === 300 && /^tiny-game\.js:\d+$/.test(crash.where), crash);
  check("the tape after the throw", (await host.get("get_tape")).steps === 300, "300 steps");

  // 6. A public page
  await host.stop();
  await tab.go("https://example.com/?taketurn=1"); // before the new host starts, or the page from step 5 asks it first
  host = await new StubHost().start(47800);
  const code = Buffer.from(file("../taketurn-endpoint.js")).toString("base64");
  await tab.js(`import("data:text/javascript;base64,${code}").then((m) => { window.connection = m.connectTakeTurn({ name: "Public", state: () => ({ x: 1 }) }); })`);
  await sleep(3000);
  check("public page, 3 s: waiting, nothing said", !tab.lines().length && !host.asks.length, [tab.lines(), host.asks.length]);
  await sleep(4000);
  check("public page, 7 s: one line, still waiting", tab.lines().length === 1 && !host.asks.length, tab.lines());
  const allowed = Date.now();
  await whole.send("Browser.grantPermissions", { origin: "https://example.com", permissions: ["loopbackNetwork"] });
  await until(() => host.live, 15000);
  check("public page, permission granted by CDP: connects with no reload", (await tab.js("connection.connected")) && (await host.get("get_state")).x === 1,
    { ms: Date.now() - allowed, asks: host.asks.map(({ try: n, waiting }) => [n, waiting ?? "-"]) });
} finally {
  if (process.platform === "win32") spawnSync("taskkill", ["/PID", String(browser.pid), "/T", "/F"]);
  else browser.kill();
  await host?.stop().catch(() => {});
  site.closeAllConnections();
  site.close();
  await sleep(1000);
  rmSync(profile, { recursive: true, force: true, maxRetries: 5 });
}
console.log(failed ? `${failed} failed` : "all passed");
process.exit(failed ? 1 : 0);
