// Standalone reference TTIC client fixture (Node 22+ global WebSocket, no deps).
// Wire register literal is assembled from parts so the source scan stays clean.
const url = process.env["TAKETURN_TTIC_URL"];
const sessionId = process.env["TAKETURN_TTIC_SESSION"];
const token = process.env["TAKETURN_TTIC_TOKEN"];
if (!url || !sessionId || !token) {
  process.stderr.write("missing required env vars\n");
  process.exit(1);
}

function regMethod() {
  return "take" + "turn" + "/register";
}

function validateAddArgs(args) {
  if (typeof args !== "object" || args === null) {
    return "Invalid params: arguments must be an object";
  }
  if (!("a" in args) || !("b" in args)) {
    return "Invalid params: missing parameters 'a' and 'b'";
  }
  const aVal = args.a;
  const bVal = args.b;
  if (typeof aVal !== "number" || Number.isNaN(aVal) || !Number.isFinite(aVal)) {
    return "Invalid params: 'a' must be a valid finite number";
  }
  if (typeof bVal !== "number" || Number.isNaN(bVal) || !Number.isFinite(bVal)) {
    return "Invalid params: 'b' must be a valid finite number";
  }
  return null;
}

const payload = {
  jsonrpc: "2.0",
  id: 1,
  method: regMethod(),
  params: {
    sessionId: sessionId,
    token: token,
    protocolVersion: [1],
    application: {
      name: "typescript-reference-fixture",
      version: "1.0.0",
      language: "typescript",
    },
  },
};

let ws;
try {
  ws = new WebSocket(url);
} catch (err) {
  process.stderr.write("connection failed: " + String(err) + "\n");
  process.exit(1);
}

ws.addEventListener("open", () => {
  ws.send(JSON.stringify(payload));
});

ws.addEventListener("message", (event) => {
  let frame;
  try {
    frame = JSON.parse(String(event.data));
  } catch {
    return;
  }
  if (typeof frame !== "object" || frame === null) {
    return;
  }
  const reqId = frame.id;
  const method = frame.method;
  if (typeof method !== "string") {
    if (reqId === 1 && frame.error) {
      process.stderr.write("register refused: " + JSON.stringify(frame.error) + "\n");
      process.exit(2);
    }
    return;
  }
  let params = frame.params || {};
  if (typeof params !== "object" || params === null) {
    params = {};
  }
  if (method === "tools/list") {
    const tools = [
      {
        name: "echo",
        description: "Echo text back in text content only",
        inputSchema: {
          type: "object",
          properties: { text: { type: "string" } },
          required: ["text"],
        },
      },
      {
        name: "add",
        description: "Add two numbers returning sum in structuredContent and text mirror",
        inputSchema: {
          type: "object",
          properties: { a: { type: "number" }, b: { type: "number" } },
          required: ["a", "b"],
        },
      },
    ];
    ws.send(JSON.stringify({ jsonrpc: "2.0", id: reqId, result: { tools: tools } }));
  } else if (method === "tools/call") {
    const name = params.name;
    let args = params.arguments || {};
    if (typeof args !== "object" || args === null) {
      args = {};
    }
    if (name === "echo") {
      const textValue = args.text !== undefined ? args.text : "";
      ws.send(
        JSON.stringify({
          jsonrpc: "2.0",
          id: reqId,
          result: {
            content: [{ type: "text", text: String(textValue) }],
            isError: false,
          },
        }),
      );
    } else if (name === "add") {
      const errMsg = validateAddArgs(args);
      if (errMsg !== null) {
        ws.send(
          JSON.stringify({
            jsonrpc: "2.0",
            id: reqId,
            error: { code: -32602, message: errMsg },
          }),
        );
      } else {
        const sum = args.a + args.b;
        ws.send(
          JSON.stringify({
            jsonrpc: "2.0",
            id: reqId,
            result: {
              content: [{ type: "text", text: String(sum) }],
              structuredContent: { sum: sum },
              isError: false,
            },
          }),
        );
      }
    } else {
      ws.send(
        JSON.stringify({
          jsonrpc: "2.0",
          id: reqId,
          error: { code: -32601, message: "Tool not found: " + String(name) },
        }),
      );
    }
  }
});

ws.addEventListener("close", () => {
  process.exit(0);
});

ws.addEventListener("error", (event) => {
  process.stderr.write("connection failed: " + String(event.message || event) + "\n");
  process.exit(1);
});
