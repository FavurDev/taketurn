// The source of taketurn-endpoint.js. Change this file, then run: node packages/endpoint/build.js
//
// It lets TakeTurn read a game in a browser page and act in it. The contract is in ENGINES.md.
// Without ?taketurn=1 in the address it does nothing. With it, the page talks only to this computer,
// and once it has registered it only answers what it is asked.

const WAIT = 5000;
const json = JSON.stringify;
const { entries, keys } = Object;
const ACTS = ["driver", "keys", "both"];
const each = (list, turn) => Object.fromEntries(entries(list).map(([key, value]) => [key, turn(value)]));
const kind = (value) => (value === null ? "null" : Array.isArray(value) ? "array" : typeof value);

/** Fills in the defaults. Throws -32602, with the argument's name, when one is missing or of the wrong type. */
function check(schemas, args) {
  const wrong = (why) => { throw { code: -32602, message: `Invalid params: ${why}` }; };
  if (kind(args) !== "object") wrong("arguments must be an object");
  for (const [key, schema] of entries(schemas)) {
    const value = args[key], types = [].concat(schema.type ?? []);
    if (value === undefined) {
      if (!("default" in schema)) wrong(`missing '${key}'`);
      args[key] = schema.default;
    } else if (types[0] && !types.some((type) => (type === "integer" ? Number.isInteger(value) : type === kind(value)))) {
      wrong(`'${key}' must be of type ${types.join(" or ")}`);
    }
  }
}

export function connectTakeTurn({ name, version = "0", state, about = {}, actions = {}, tools = {}, resources = [], ready, round, staysAwake, letGo }) {
  const connection = { acts: "driver", connected: false };
  const address = new URLSearchParams(globalThis.location?.search);
  if (address.get("taketurn") !== "1") return connection;

  /** Say a line in the console, once. */
  const told = {};
  const tell = (line) => { told[line] ||= [console.log(`TakeTurn: ${line}`)]; };

  // Short names, used often below: this file has to stay small
  const later = setTimeout, cancel = clearTimeout, listen = addEventListener;

  // The state

  let last, text, live, crash = null;
  const short = (_, value) => (typeof value === "number" && round >= 0 ? +value.toFixed(round) : value);

  /** The state as JSON. A frozen object is a finished snapshot, so its text is made once and used again. */
  const read = () => {
    let now = last;
    try { now = state(); } catch (error) { crashed(error); }
    if (!text || now !== last || !Object.isFrozen(now)) text = json({ ...now, crash }, short);
    last = now;
    return text;
  };

  /** The first error wins. Later ones are counted. */
  const crashed = (error, event = {}) => {
    text = "";
    if (crash) {
      crash.more = (crash.more ?? 0) + 1;
      return;
    }
    let now = last;
    try { now = state(); } catch {}
    const at = /[^(\s]*?([^/\\(\s?]+)(\?[^:\s]*)?:(\d+):\d+/.exec(event.filename ? `${event.filename}:${event.lineno}:${event.colno}` : error?.stack);
    crash = {
      message: String(error ?? event.message),
      where: at && `${at[1]}:${at[3]}`,
      at: at?.[0], // the served file, for the host to look up in the source
      step: error?.step ?? now?.step ?? null,
      t: now?.time ?? null,
    };
  };
  // Browsers send the ResizeObserver one when nothing is broken.
  listen("error", (event) => /^ResizeObserver/.test(event.message) || crashed(event.error, event));
  listen("unhandledrejection", (event) => crashed(event.reason));

  // The agent's own window is often in front. While the host plays, the game does not hear of that. A text field still does.
  if (staysAwake) {
    for (const type of ["blur", "visibilitychange"]) {
      listen(type, (event) => live && connection.acts !== "keys" && !event.target.tagName && event.stopImmediatePropagation(), true);
    }
  }

  // The calls. raw answers JSON text. run answers a value, a promise or nothing.

  const tidy = (list) => each(list, (tool) => ({
    ...tool,
    args: each(tool.args ?? {}, (schema) => (typeof schema === "string" ? { type: schema } : schema)),
    run: (args) => tool.run(args),
  }));
  const reload = () => {
    later(() => location.reload(), 50);
    return { reloading: true };
  };
  const shown = { actions: tidy(actions), tools: tidy({ reset: { about: "Restart the page", run: reload }, ...tools }) };
  const { reset } = shown.tools, restart = reset.run;
  reset.run = async (args) => {
    letGo?.();
    const answer = await restart(args);
    text = crash = null;
    return answer;
  };

  const profile = {
    "taketurn.readiness": {
      about: "Ready?",
      run: async () => (!ready || (await ready()) ? { ready: true } : { ready: false, detail: "loading" }),
    },
    "taketurn.state": { about: "Under state", raw: () => `{"state":${read()}}` },
  };
  if (tools.reset) {
    profile["taketurn.reset"] = {
      about: "By seed",
      args: { seed: { type: "integer", default: 0 } },
      run: async (args) => {
        check(reset.args, args);
        await reset.run(args);
        return { reset: true };
      },
    };
  }

  const all = {
    __proto__: null,
    ...shown.tools,
    ...shown.actions,
    get_state: { about: "The game now", raw: read },
    describe: {
      about: "Its values and actions",
      run: () => ({
        name, version, about, ...shown,
        profile: keys(profile),
        notes: ["State moves between reads unless the game is held, paused or over"],
      }),
    },
    set_acts: {
      about: "Who presses",
      args: { acts: { type: "string", enum: ACTS } },
      run: ({ acts }) => {
        if (!ACTS.includes(acts)) throw "acts is driver, keys or both";
        connection.acts = acts;
        return { acts };
      },
    },
    reload: { about: "Reload", run: reload },
    ...profile,
  };

  const missing = (what, name) => { throw { code: -32601, message: `${what} not found: ${name}` }; };
  const methods = {
    __proto__: null,
    "tools/list": () => json({
      tools: entries(all).map(([name, { about = "", args = {} }]) => ({
        name,
        description: about,
        inputSchema: { type: "object", properties: args, required: keys(args).filter((key) => !("default" in args[key])) },
      })),
    }),
    "resources/list": () => json({ resources }),
    // A package for taketurn-host: protocol/game-package.md. The library asks only for a name from the list
    "resources/read": async ({ uri }) => json({ contents: [{ uri, text: await resources.find((one) => one.uri === uri).read() }] }),
    "tools/call": async ({ name, arguments: args = {} }) => {
      const tool = all[name];
      if (!tool) missing("Tool", name);
      let body, words, isError = false;
      try {
        check(tool.args ?? {}, args);
        if (name === "play_tape") text = crash = null; // a new run, as after reset
        body = await (tool.raw ?? tool.run)(args);
        if (!tool.raw) body = json(body === undefined ? {} : kind(body) === "object" ? body : { value: body });
        words = body;
        const size = Math.ceil(new TextEncoder().encode(body).length / 1024);
        if (size > 900) throw `${name} answered ${size} KB. The limit is 900 KB`;
        if (size > 64) words = "Long answer. Read structuredContent";
      } catch (error) {
        if (error?.code === -32602) throw error;
        words = String(error?.message || error);
        body = json({ error: words });
        isError = true;
      }
      return `{"content":[{"type":"text","text":${json(words)}}],"structuredContent":${body},"isError":${isError}}`;
    },
  };

  const answer = async ({ id, method, params }) => {
    let said;
    try {
      if (!methods[method]) missing("Method", method);
      said = `"result":${await methods[method](params ?? {})}`;
    } catch ({ code = -32603, message }) {
      said = `"error":${json({ code, message })}`;
    }
    return `{"jsonrpc":"2.0","id":${json(id)},${said}}`;
  };

  // The connection

  const local = /^(127\.[\d.]+|\[::1]|(.+\.)?localhost)$/.test(location.hostname);
  const page = Math.random().toString(36).slice(2);
  let tries = 1, waited = false, code = "";

  /** After 4 s of silence on a public page, say what Chrome is waiting for. */
  const hint = () => (local ? 0 : later(tell, 4000, "Chrome is asking if this page may reach your computer. Choose Allow."));
  const mark = (next) => {
    if (code + next) document.title = document.title.replace(code, "") + next;
    code = next;
  };

  /** On a public page a request waits while Chrome asks. It is never canceled. If it is still stuck 5 s after Allow, one more is sent. */
  const get = (url) => new Promise((yes, no) => {
    let open = true;
    const send = () => open && fetch(url, { cache: "no-store", signal: local ? AbortSignal.timeout(10000) : null })
      .then((response) => response.json()).then(yes, no).finally(() => { open = false; });
    send();
    if (!local) {
      navigator.permissions?.query({ name: "loopback-network" }).then((permission) => {
        permission.onchange = () => permission.state === "granted" && later(send, WAIT);
      }, () => {});
    }
  });

  // The host that opened this page put its own port in the address. Without one, a host is on one of the usual ten.
  const own = +address.get("taketurn_port");
  const ask = async () => {
    for (let port = own || 47800; port < (own ? own + 1 : 47810); port++) {
      const timer = hint();
      const query = new URLSearchParams({ name, title: document.title, page, try: tries, ...(waited && { waiting: "prompt" }) });
      try {
        const found = await get(`http://127.0.0.1:${port}/connect?${query}`);
        if (found.url || found.error) return found;
      } catch {} finally { cancel(timer); }
    }
    return {};
  };

  /** One socket, from dialing to its end. Answers how it ended: served, waited, failed or stop. */
  const dial = ({ url, session, token }) => new Promise((end) => {
    const began = Date.now(), socket = new WebSocket(url);
    let slow, queue = Promise.resolve(), timer = local ? later(() => done(), WAIT) : hint();
    const late = () => (slow ??= !local && Date.now() - began > WAIT);
    const done = (how = live ? "served" : late() ? "waited" : "failed") => {
      cancel(timer);
      connection.connected = live = false;
      socket.onmessage = socket.onclose = null;
      socket.close();
      end(how);
      if (how === "served") letGo?.(); // nobody steers any more
    };
    socket.onclose = () => done();
    socket.onopen = () => {
      late();
      cancel(timer);
      timer = later(() => done(), WAIT);
      socket.send(json({
        jsonrpc: "2.0", id: 1, method: "taketurn/register",
        params: { sessionId: session, token, protocolVersion: [1], application: { name, version, language: "javascript" } },
      }));
    };
    socket.onmessage = ({ data }) => {
      let message;
      try { message = JSON.parse(data); } catch {}
      const { id, method, result, error } = message ?? {};
      if (method) {
        // In order, one at a time. A message with no id gets no answer.
        if (id != null) queue = queue.then(async () => socket.send(await answer(message)));
      } else if (id === 1 && !live) {
        if (result?.status === "registered") {
          cancel(timer);
          connection.connected = live = true;
          mark("");
        } else if (error?.code === -32600) {
          tell(`The host refused this file: ${error.message}`);
          done("stop");
        } else done();
      }
    };
  });

  (async () => {
    for (;;) {
      const found = await ask(), { error } = found;
      let pause = { ambiguous: 250, starting: 1000 }[error] ?? 2000;
      if (error === "replaced") return;
      if (error === "ambiguous") mark(` ${found.code}`);
      if (found.fix) { // origin_not_allowed
        tell(`This address is not allowed yet. Run: ${found.fix}`);
        pause = 10000;
      }
      if (found.url) {
        const how = await dial(found).catch(() => "failed");
        if (how === "stop") return;
        waited = how === "waited";
        pause = 250;
        if (how === "served") tries = 1;
        // Three tries, then a slower pace.
        if (how === "failed") tries < 3 ? tries++ : (pause = 2000);
      }
      await new Promise((go) => later(go, pause));
    }
  })();
  return connection;
}
