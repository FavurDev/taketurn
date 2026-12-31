// A stand-in for a browser page and for the host: /connect, and the library's listener with its close codes.
import { createHash } from "node:crypto";
import { createServer } from "node:http";
import { connectTakeTurn } from "../taketurn-endpoint.js";

export const sleep = (ms) => new Promise((go) => setTimeout(go, ms));

export async function until(what, ms = 9000) {
  for (const end = Date.now() + ms; Date.now() < end; await sleep(5)) {
    const value = what();
    if (value) return value;
  }
  throw new Error(`Never happened: ${what}`);
}

// The page

const realFetch = globalThis.fetch, RealSocket = globalThis.WebSocket;

/** Puts a page's globals in place. Every request, socket, console line and message sent is kept. */
export function openPage({ address = "http://localhost:5173/?taketurn=1", title = "My Game", ports = {} } = {}) {
  const { hostname, search } = new URL(address);
  const page = { asked: [], sockets: [], sent: [], lines: [], listeners: [], reloads: 0, ports, title };
  page.fire = (type, event) => page.listeners.filter(([of]) => of === type).forEach(([, run]) => run(event));
  globalThis.location = { hostname, search, reload: () => page.reloads++ };
  globalThis.document = { get title() { return page.title; }, set title(text) { page.title = text; } };
  globalThis.addEventListener = (type, run) => page.listeners.push([type, run]);
  // The endpoint asks 47800 to 47809. The stub is on a free port, so a real host on this computer is never touched.
  globalThis.fetch = (url, options) => {
    const { port, searchParams } = new URL(url);
    page.asked.push({ port: Number(port), at: Date.now(), ...Object.fromEntries(searchParams) });
    const host = page.ports[port];
    if (!host) return Promise.reject(new TypeError("Failed to fetch"));
    if (typeof host === "function") return host(url, options);
    return realFetch(url.replace(`:${port}`, `:${host.port}`), options);
  };
  globalThis.WebSocket = class extends RealSocket {
    constructor(url) {
      super(url);
      page.sockets.push(url);
    }
    send(text) {
      page.sent.push(text);
      super.send(text);
    }
  };
  const log = console.log;
  console.log = (line) => (String(line).startsWith("TakeTurn") ? page.lines.push(line) : log(line));
  page.close = () => { console.log = log; };
  return page;
}

// The host

const TOKEN = "stub-token-not-a-real-one";

export class StubHost {
  /** connect: what /connect answers, one entry an ask, the last for good. register: the same, for each socket. */
  constructor({ connect = ["ok"], register = ["ok"] } = {}) {
    Object.assign(this, { connect, register, asks: [], sockets: [], log: [], nextId: 2, waiting: new Map() });
  }

  async start(port = 0) {
    this.server = createServer((request, response) => this.#ask(request, response));
    this.server.on("upgrade", (request, socket) => this.#upgrade(request, socket));
    await new Promise((go) => this.server.listen(port, "127.0.0.1", go));
    this.port = this.server.address().port;
    return this;
  }

  async stop() {
    for (const socket of this.sockets) socket.raw.destroy();
    this.server.closeAllConnections();
    await new Promise((go) => this.server.close(go));
  }

  /** Ends the page's loop for good, as a newer page would. */
  async replace() {
    this.connect = ["replaced"];
    const before = this.asks.length;
    await until(() => {
      for (const socket of this.sockets) socket.raw.destroy(); // each time: one may still be on its way, from the ask before
      return this.asks.length > before;
    }, 2600).catch(() => {});
    await sleep(20);
    await this.stop();
  }

  #turn(list) { return list.length > 1 ? list.shift() : list[0]; }

  #ask(request, response) {
    const query = Object.fromEntries(new URL(request.url, "http://x").searchParams);
    this.asks.push({ ...query, at: Date.now() });
    const kind = this.#turn(this.connect);
    const [status, body] = {
      ok: [200, { url: `ws://127.0.0.1:${this.port}/ttic/v1`, session: `ses_${this.asks.length}`, token: TOKEN }],
      origin: [403, { error: "origin_not_allowed", fix: "taketurn-host allow https://game.example" }],
      replaced: [409, { error: "replaced" }],
      ambiguous: [409, { error: "ambiguous", code: "tt-4821" }],
      starting: [503, { error: "starting" }],
      stranger: [404, "<html>not a host</html>"],
    }[kind];
    response.writeHead(status, { "content-type": "application/json", connection: "close", "access-control-allow-origin": request.headers.origin ?? "null" });
    response.end(typeof body === "string" ? body : JSON.stringify(body));
  }

  #upgrade(request, raw) {
    const mode = this.#turn(this.register);
    if (mode === "refuse") return raw.destroy();
    raw.on("error", () => {});
    // A socket that does not open for a while, as on a public page while Chrome's prompt is up.
    if (mode === "late" || mode === "late token") return setTimeout(() => this.#open(request, raw, mode.slice(5) || "ok"), 5400);
    this.#open(request, raw, mode);
  }

  #open(request, raw, mode) {
    const accept = createHash("sha1").update(request.headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").digest("base64");
    raw.write(`HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: ${accept}\r\n\r\n`);
    const socket = { raw, mode, openedAt: Date.now(), frames: [] };
    this.sockets.push(socket);
    let left = Buffer.alloc(0);
    raw.on("close", () => { socket.closedAt = Date.now(); });
    raw.on("data", (data) => {
      left = Buffer.concat([left, data]);
      for (let frame; (frame = readFrame(left)); left = left.subarray(frame.size)) {
        if (frame.opcode === 8) raw.end();
        if (frame.opcode === 1) this.#hear(socket, frame.text);
      }
    });
  }

  #hear(socket, text) {
    const message = JSON.parse(text);
    socket.frames.push(message);
    this.log.push({ from: "page", at: Date.now(), id: message.id, method: message.method, bytes: Buffer.byteLength(text) });
    if (socket.frames.length === 1) return this.#register(socket, message);
    this.waiting.get(message.id)?.(message);
    this.waiting.delete(message.id);
  }

  #register(socket, message) {
    const say = (body) => this.write(socket, { jsonrpc: "2.0", id: message.id, ...body });
    if (socket.mode === "silent") return;
    if (socket.mode === "token") {
      say({ error: { code: -32000, message: "Authentication rejected" } });
      return this.#close(socket, 1008);
    }
    if (socket.mode === "bad") {
      say({ error: { code: -32600, message: "Unsupported protocol version" } });
      return this.#close(socket, 1002);
    }
    if (socket.mode === "drop") return socket.raw.destroy();
    say({ result: { status: "registered", protocolVersion: 1, capabilities: { tools: true, resources: true } } });
    this.live = socket;
  }

  #close(socket, code) {
    socket.raw.write(Buffer.from([0x88, 2, code >> 8, code & 255]));
    socket.raw.end();
  }

  write(socket, message) {
    const body = Buffer.from(typeof message === "string" ? message : JSON.stringify(message));
    const size = body.length < 126 ? Buffer.from([0x81, body.length]) : Buffer.from([0x81, 126, body.length >> 8, body.length & 255]);
    if (message.id !== undefined) this.log.push({ from: "host", at: Date.now(), id: message.id, method: message.method });
    socket.raw.write(Buffer.concat([size, body]));
  }

  /** Ask the page something. Gives the whole answer. */
  ask(method, params, id = this.nextId++) {
    return new Promise((go) => {
      this.waiting.set(id, go);
      this.write(this.live, { jsonrpc: "2.0", id, method, ...(params && { params }) });
    });
  }

  call(name, args) { return this.ask("tools/call", { name, ...(args && { arguments: args }) }); }

  /** The answer's object, for a call that must work. */
  async get(name, args) {
    const { result, error } = await this.call(name, args);
    if (error || result.isError) throw new Error(JSON.stringify(error ?? result));
    return result.structuredContent;
  }
}

function readFrame(data) {
  if (data.length < 2) return;
  let size = data[1] & 127, at = 2;
  if (size === 126) { if (data.length < 4) return; size = data.readUInt16BE(2); at = 4; }
  else if (size === 127) { if (data.length < 10) return; size = Number(data.readBigUInt64BE(2)); at = 10; }
  if (data.length < at + 4 + size) return;
  const mask = data.subarray(at, at + 4), body = Buffer.from(data.subarray(at + 4, at + 4 + size));
  for (let i = 0; i < size; i++) body[i] ^= mask[i & 3];
  return { opcode: data[0] & 15, text: body.toString(), size: at + 4 + size };
}

/** A page with this game on it, connected to a new stub host. */
export async function connected(options, setup = {}) {
  const host = await new StubHost(setup).start();
  const page = openPage({ ...setup, ports: { 47800: host } });
  const connection = connectTakeTurn(options);
  await until(() => connection.connected, 20000);
  return { host, page, connection, end: async () => { await host.replace(); page.close(); } };
}

export { connectTakeTurn };
