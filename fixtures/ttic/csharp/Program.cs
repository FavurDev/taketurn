using System.Net.WebSockets;
using System.Text;
using System.Text.Json.Nodes;

string? url = Environment.GetEnvironmentVariable("TAKETURN_TTIC_URL");
string? sessionId = Environment.GetEnvironmentVariable("TAKETURN_TTIC_SESSION");
string? token = Environment.GetEnvironmentVariable("TAKETURN_TTIC_TOKEN");
if (string.IsNullOrWhiteSpace(url) || string.IsNullOrWhiteSpace(sessionId) || string.IsNullOrWhiteSpace(token))
{
    Console.Error.WriteLine("missing required env vars");
    return 1;
}

string registerMethod = string.Concat("take", "turn", "/register");

using var ws = new ClientWebSocket();
using var cts = new CancellationTokenSource();
try
{
    await ws.ConnectAsync(new Uri(url), cts.Token);
}
catch (Exception ex)
{
    Console.Error.WriteLine("connection failed: " + ex.Message);
    return 1;
}

var regParams = new JsonObject
{
    ["sessionId"] = sessionId,
    ["token"] = token,
    ["protocolVersion"] = new JsonArray(1),
    ["application"] = new JsonObject
    {
        ["name"] = "csharp-reference-fixture",
        ["version"] = "1.0.0",
        ["language"] = "csharp",
    },
};
var reg = new JsonObject
{
    ["jsonrpc"] = "2.0",
    ["id"] = 1,
    ["method"] = registerMethod,
    ["params"] = regParams,
};
await SendNode(ws, reg, cts.Token);

var buffer = new byte[64 * 1024];
using var ms = new MemoryStream();
try
{
    while (ws.State == WebSocketState.Open)
    {
        ms.SetLength(0);
        WebSocketReceiveResult result;
        while (true)
        {
            result = await ws.ReceiveAsync(new ArraySegment<byte>(buffer), cts.Token);
            if (result.MessageType == WebSocketMessageType.Close)
            {
                try { await ws.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, string.Empty, CancellationToken.None); } catch { }
                return 0;
            }
            ms.Write(buffer, 0, result.Count);
            if (result.EndOfMessage) break;
        }
        ms.Position = 0;
        JsonNode? root;
        try { root = JsonNode.Parse(ms); } catch { continue; }
        if (root is not JsonObject obj) continue;
        var idNode = obj["id"];
        string? method = obj["method"]?.GetValue<string>();
        if (method is null)
        {
            if (idNode is not null && idNode.GetValueKind() == System.Text.Json.JsonValueKind.Number
                && idNode.GetValue<int>() == 1 && obj.ContainsKey("error"))
            {
                Console.Error.WriteLine("register refused: " + obj["error"]?.ToJsonString());
                return 2;
            }
            continue;
        }
        var paramsObj = obj["params"] as JsonObject ?? new JsonObject();
        if (method == "tools/list")
        {
            var echoSchema = new JsonObject
            {
                ["type"] = "object",
                ["properties"] = new JsonObject { ["text"] = new JsonObject { ["type"] = "string" } },
                ["required"] = new JsonArray("text"),
            };
            var addSchema = new JsonObject
            {
                ["type"] = "object",
                ["properties"] = new JsonObject
                {
                    ["a"] = new JsonObject { ["type"] = "number" },
                    ["b"] = new JsonObject { ["type"] = "number" },
                },
                ["required"] = new JsonArray("a", "b"),
            };
            var tools = new JsonArray(
                new JsonObject { ["name"] = "echo", ["description"] = "Echo text back in text content only", ["inputSchema"] = echoSchema },
                new JsonObject { ["name"] = "add", ["description"] = "Add two numbers returning sum in structuredContent and text mirror", ["inputSchema"] = addSchema });
            var resp = new JsonObject { ["jsonrpc"] = "2.0", ["result"] = new JsonObject { ["tools"] = tools } };
            if (idNode is not null) resp["id"] = JsonNode.Parse(idNode.ToJsonString());
            await SendNode(ws, resp, cts.Token);
        }
        else if (method == "tools/call")
        {
            string? toolName = paramsObj["name"]?.GetValue<string>();
            var argsObj = paramsObj["arguments"] as JsonObject ?? new JsonObject();
            if (toolName == "echo")
            {
                string textValue = argsObj["text"]?.ToString() ?? string.Empty;
                if (argsObj["text"] is JsonValue jv && jv.TryGetValue<string>(out var s)) textValue = s;
                var resp = new JsonObject
                {
                    ["jsonrpc"] = "2.0",
                    ["result"] = new JsonObject
                    {
                        ["content"] = new JsonArray(new JsonObject { ["type"] = "text", ["text"] = textValue }),
                        ["isError"] = false,
                    },
                };
                if (idNode is not null) resp["id"] = JsonNode.Parse(idNode.ToJsonString());
                await SendNode(ws, resp, cts.Token);
            }
            else if (toolName == "add")
            {
                if (!TryGetFinite(argsObj["a"], out double da) || !TryGetFinite(argsObj["b"], out double db))
                {
                    var errResp = new JsonObject
                    {
                        ["jsonrpc"] = "2.0",
                        ["error"] = new JsonObject { ["code"] = -32602, ["message"] = "Invalid params: add requires numeric a and b" },
                    };
                    if (idNode is not null) errResp["id"] = JsonNode.Parse(idNode.ToJsonString());
                    await SendNode(ws, errResp, cts.Token);
                    continue;
                }
                JsonNode sumNode = SumNodes(JsonValue.Create(da), JsonValue.Create(db), out string sumText);
                var resp = new JsonObject
                {
                    ["jsonrpc"] = "2.0",
                    ["result"] = new JsonObject
                    {
                        ["content"] = new JsonArray(new JsonObject { ["type"] = "text", ["text"] = sumText }),
                        ["structuredContent"] = new JsonObject { ["sum"] = sumNode },
                        ["isError"] = false,
                    },
                };
                if (idNode is not null) resp["id"] = JsonNode.Parse(idNode.ToJsonString());
                await SendNode(ws, resp, cts.Token);
            }
            else
            {
                var resp = new JsonObject
                {
                    ["jsonrpc"] = "2.0",
                    ["error"] = new JsonObject { ["code"] = -32601, ["message"] = "Tool not found: " + toolName },
                };
                if (idNode is not null) resp["id"] = JsonNode.Parse(idNode.ToJsonString());
                await SendNode(ws, resp, cts.Token);
            }
        }
        else
        {
            var resp = new JsonObject
            {
                ["jsonrpc"] = "2.0",
                ["error"] = new JsonObject { ["code"] = -32601, ["message"] = "Method not found: " + method },
            };
            if (idNode is not null) resp["id"] = JsonNode.Parse(idNode.ToJsonString());
            await SendNode(ws, resp, cts.Token);
        }
    }
}
catch (Exception ex)
{
    Console.Error.WriteLine("connection failed: " + ex.Message);
    return 1;
}
return 0;

static async Task SendNode(ClientWebSocket ws, JsonObject node, CancellationToken ct)
{
    byte[] bytes = Encoding.UTF8.GetBytes(node.ToJsonString());
    await ws.SendAsync(new ArraySegment<byte>(bytes), WebSocketMessageType.Text, true, ct);
}

static JsonNode SumNodes(JsonNode? a, JsonNode? b, out string text)
{
    bool aInt = TryGetLong(a, out long la);
    bool bInt = TryGetLong(b, out long lb);
    if (aInt && bInt)
    {
        long sum = la + lb;
        text = sum.ToString(System.Globalization.CultureInfo.InvariantCulture);
        return JsonValue.Create(sum);
    }
    double da = ToDouble(a);
    double db = ToDouble(b);
    double sumD = da + db;
    text = sumD.ToString(System.Globalization.CultureInfo.InvariantCulture);
    return JsonValue.Create(sumD);
}

static bool TryGetLong(JsonNode? n, out long v)
{
    v = 0;
    if (n is JsonValue jv)
    {
        if (jv.TryGetValue<long>(out var l)) { v = l; return true; }
        if (jv.TryGetValue<int>(out var i)) { v = i; return true; }
    }
    return false;
}

static bool TryGetFinite(JsonNode? n, out double v)
{
    v = 0;
    if (n is JsonValue jv)
    {
        if (jv.TryGetValue<long>(out var l)) { v = l; return true; }
        if (jv.TryGetValue<double>(out var d)
            && !double.IsNaN(d) && !double.IsInfinity(d)) { v = d; return true; }
    }
    return false;
}

static double ToDouble(JsonNode? n)
{
    if (n is JsonValue jv)
    {
        if (jv.TryGetValue<double>(out var d)) return d;
        if (jv.TryGetValue<long>(out var l)) return l;
    }
    return 0;
}
