// TakeTurn endpoint 1.0.0 for C#. MIT license. Does nothing unless the game is started with ?taketurn=1.
//
// Lets TakeTurn (https://github.com/FavurDev/taketurn) read your running game and act in it. For MonoGame, Godot's C#
// and plain .NET 8. In Unity use TakeTurnUnity.cs, which goes on top of this file.
//
//     readonly TakeTurnStick move = new TakeTurnStick();         // your input code asks these beside the real keys:
//     readonly TakeTurnButton jump = new TakeTurnButton();       //     if (keys.IsKeyDown(Keys.Space) || jump.Down)
//
//     taketurn = new TakeTurnEndpoint("My Game") { Title = () => Window.Title, SetTitle = t => Window.Title = t };
//     taketurn.State = () => new Dictionary<string, object> { ["player"] = player, ["score"] = score, ["over"] = over };
//     taketurn.About["player"] = "z is the height on screen. 420 is the ground";
//     taketurn.AddStick("move", "Walk. Holds until changed. 0 stops", move);
//     taketurn.AddButton("jump", "Jump, from the ground", jump);
//     taketurn.AddTool("reset", "Start again", args => NewGame(args.Whole("seed")), ("seed", 1));
//     taketurn.Start();
//
// Then call taketurn.Frame() first in every Update. Where you catch an error of the game, call taketurn.Crashed(error).
// It talks to 127.0.0.1 and to no other address, on a thread of its own, and it only answers what it is asked.

using System;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;

/// <summary>A key that TakeTurn can hold down. Your input code asks it beside the real one.</summary>
public sealed class TakeTurnButton {
    public bool Down { get; private set; }
    public bool Pressed { get; internal set; } // true only in the frame in which it went down
    public Action<bool> Changed; // called when it goes down and when it comes up, for a game that wants to be told
    internal double Until;
    internal void Set(bool down) {
        if (Down == down) return;
        Down = Pressed = down;
        Changed?.Invoke(down);
    }
}

/// <summary>A direction that TakeTurn can hold. X and Z go from -1 to 1.</summary>
public sealed class TakeTurnStick {
    public float X, Z;
    public Action<float, float> Changed;
    internal void Set(float x, float z) {
        if (X == x && Z == z) return;
        (X, Z) = (x, z);
        Changed?.Invoke(x, z);
    }
}

/// <summary>What an action was asked with. Defaults are filled in and types are checked, so (string)args["name"] is safe.</summary>
public sealed class TakeTurnArgs : Dictionary<string, object> {
    public float Number(string name) => Convert.ToSingle(this[name]);
    public int Whole(string name) => unchecked((int)Convert.ToInt64(this[name]));
}

public sealed class TakeTurnEndpoint {
    /// <summary>What a good player looks at. Lists, dictionaries and vectors may be in it as they are.</summary>
    public Func<Dictionary<string, object>> State;
    public readonly Dictionary<string, object> About = new Dictionary<string, object>(); // what a value of the state means
    public Func<string> Title; // the title of the game's window. All of these are called on the game's thread
    public Action<string> SetTitle;
    public Func<bool> Ready = () => true; // false while a scene loads. The state is not read then
    public Action<string> Log = Console.Error.WriteLine;
    public bool Connected => _connected;
    const int Step = 5000; // how long one step of connecting may take (ms)
    sealed class Tool {
        public string About; public Dictionary<string, object> Args; public Func<TakeTurnArgs, object> Run;
    }
    /// <summary>An answer that is JSON already.</summary>
    sealed class Told { public string Json, Error; }
    /// <summary>Something for the game's thread to do. The socket's thread waits until it is done.</summary>
    sealed class Call {
        public Func<object> Run; public IEnumerator Steps; public object Answer; public Told Told; public bool Begun;
        public readonly ManualResetEventSlim Done = new ManualResetEventSlim();
    }

    readonly string _name, _version;
    readonly Dictionary<string, Tool> _actions = new Dictionary<string, Tool>(), _tools = new Dictionary<string, Tool>();
    readonly List<TakeTurnButton> _buttons = new List<TakeTurnButton>();
    readonly List<TakeTurnStick> _sticks = new List<TakeTurnStick>();
    readonly List<Call> _calls = new List<Call>();
    readonly Stopwatch _clock = Stopwatch.StartNew();
    readonly ManualResetEventSlim _stop = new ManualResetEventSlim(), _crashRead = new ManualResetEventSlim();
    Dictionary<string, Tool> _all;
    Dictionary<string, object> _state;
    ClientWebSocket _socket;
    string _shownMark = "";
    volatile string _title, _mark = "", _last; // _last: the state as JSON, from the last frame
    volatile bool _started, _connected, _ended, _dying, _moved; // _moved: the action "move" was asked for
    volatile Dictionary<string, object> _crash;
    public TakeTurnEndpoint(string name, string version = "1.0.0") => (_name, _version) = (name, version);
    /// <summary>Was the game started for TakeTurn?</summary>
    public static bool Wanted => Environment.GetCommandLineArgs().Contains("?taketurn=1") || Env("TAKETURN_TTIC_URL") != null;

    // --- What the game shares. Call these before Start ---
    /// <summary>What the player can do. args: a name and its default, which gives the type: 0.0 is a number, 0 a whole number,
    /// then "" and false. Or a Dictionary with a JSON schema. run answers nothing, or a Dictionary, {"error": "why"} when it
    /// cannot do it. A run that needs many frames is an IEnumerator: each "yield return null" waits for the next frame, and a
    /// Dictionary that it yields is its answer.</summary>
    public void AddAction(string name, string about, Func<TakeTurnArgs, object> run, params (string, object)[] args) =>
        _actions[name] = Make(about, run, args);
    public void AddAction(string name, string about, Action<TakeTurnArgs> run, params (string, object)[] args) =>
        AddAction(name, about, asked => { run(asked); return null; }, args);
    /// <summary>The same for a tester. Every game needs a "reset". The same seed should make the same run.</summary>
    public void AddTool(string name, string about, Func<TakeTurnArgs, object> run, params (string, object)[] args) =>
        _tools[name] = Make(about, run, args);
    public void AddTool(string name, string about, Action<TakeTurnArgs> run, params (string, object)[] args) =>
        AddTool(name, about, asked => { run(asked); return null; }, args);
    /// <summary>One press. seconds: how long it stays down, when a rule does not say.</summary>
    public void AddButton(string name, string about, TakeTurnButton button, double seconds = 0.1) {
        _buttons.Add(button);
        AddAction(name, about, args => {
            if (button.Down) return; // asked again while it is down: it is the same press
            button.Until = _clock.Elapsed.TotalSeconds + args.Number("seconds");
            button.Set(true);
        }, ("seconds", Json(("type", "number"), ("default", seconds), ("minimum", 0.02), ("maximum", 10))));
    }
    /// <summary>Walking. fromAbove: the game is seen from above, so there is a z too.</summary>
    public void AddStick(string name, string about, TakeTurnStick stick, bool fromAbove = false) {
        float Unit(TakeTurnArgs args, string key) => Math.Max(-1, Math.Min(1, args.Number(key)));
        _sticks.Add(stick);
        if (fromAbove) AddAction(name, about, args => stick.Set(Unit(args, "x"), Unit(args, "z")), ("x", 0.0), ("z", 0.0));
        else AddAction(name, about, args => stick.Set(Unit(args, "x"), 0), ("x", 0.0));
    }
    /// <summary>Starts, when somebody asked for it. always: you have asked in a way of your own, as in Unity's editor.</summary>
    public void Start(bool always = false) {
        if (_started || !always && !Wanted) return;
        _started = true;
        _all = EveryTool();
        AppDomain.CurrentDomain.UnhandledException += OnUnhandled;
        new Thread(Run) { IsBackground = true, Name = "TakeTurn" }.Start();
    }

    public void Stop() {
        AppDomain.CurrentDomain.UnhandledException -= OnUnhandled;
        _stop.Set();
        _socket?.Abort();
        LetGo();
    }

    public void LetGo() {
        foreach (var button in _buttons) button.Set(false);
        foreach (var stick in _sticks) stick.Set(0, 0);
        if (!_moved) return;
        _moved = false; // a "move" of your own is called with its defaults, when it has them all: they mean "stand still"
        var args = new TakeTurnArgs();
        try {
            if (Check(_all["move"].Args, args) == null) _all["move"].Run(args);
        } catch (Exception error) { Log($"TakeTurn: {error}"); }
    }

    // --- On the game's thread ---
    /// <summary>Call this once a frame, on the game's thread, before the game reads its input.</summary>
    public void Frame() {
        if (!_started) return;
        if (_ended) { _ended = false; LetGo(); }
        foreach (var button in _buttons) {
            button.Pressed = false;
            if (button.Down && _clock.Elapsed.TotalSeconds >= button.Until) button.Set(false);
        }
        if (!_connected || _shownMark != "") ShowMark();
        var done = new List<Call>();
        while (true) {
            Call call;
            lock (_calls) call = _calls.FirstOrDefault();
            if (call == null || !Finished(call)) break; // what is not finished goes on in the next frame
            lock (_calls) _calls.Remove(call);
            done.Add(call);
        }
        try {
            if (_connected && Ready() && State != null) _last = Write(_state = State());
        } catch (Exception error) { Crashed(error); }
        if (_connected) _last ??= "{}";
        foreach (var call in done) call.Done.Set(); // only now, so that the next get_state shows what the call did
    }

    void ShowMark() {
        var title = Title?.Invoke() ?? _name;
        if (SetTitle != null && _shownMark != _mark) {
            if (_shownMark != "") title = title.Replace(_shownMark, "");
            _shownMark = _mark;
            SetTitle(title += _shownMark);
        }
        _title = title;
    }

    bool Finished(Call call) {
        try {
            if (!call.Begun) {
                call.Begun = true;
                call.Answer = call.Run();
                if ((call.Steps = call.Answer as IEnumerator) != null) call.Answer = null;
            }
            if (call.Steps != null && call.Steps.MoveNext()) {
                if (call.Steps.Current is IDictionary answer) call.Answer = answer;
                else if (call.Steps.Current != null) throw new NotSupportedException("TakeTurn waits with yield return null, and for nothing else");
                return false;
            }
        } catch (Exception error) {
            Crashed(error);
            call.Answer = Json(("error", error.Message));
        }
        call.Told = Tell(call.Answer);
        return true;
    }

    IEnumerator Reset(TakeTurnArgs args) {
        LetGo();
        var answer = _tools["reset"].Run(args);
        if (answer is IEnumerator steps) while (steps.MoveNext()) yield return steps.Current;
        else if (answer is IDictionary) yield return answer;
        _crash = null;
    }

    // --- An error that the game did not catch ---
    public void Crashed(Exception error) => Crashed($"{error.GetType().Name}: {error.Message}", Where(error.StackTrace));
    /// <summary>The first error wins. Later ones are counted. where: "Player.cs:88".</summary>
    public void Crashed(string message, string where) {
        lock (_crashRead) {
            object Of(Dictionary<string, object> from, string key) => from != null && from.TryGetValue(key, out var value) ? value : null;
            if (_crash == null) _crashRead.Reset();
            _crash = _crash != null ? new Dictionary<string, object>(_crash) { ["more"] = (Of(_crash, "more") as int? ?? 0) + 1 }
                : Json(("message", message), ("where", where), ("step", Of(_state, "step")), ("t", Of(_state, "time")));
        }
    }
    /// <summary>The first line of a stack that is in the game's own code, as "Player.cs:88".</summary>
    public static string Where(string stack) {
        var at = Regex.Match(stack ?? "", @"[\\/](?!TakeTurn(?:Endpoint|Unity)\.cs)([^\\/:\n]+\.cs):(?:line )?(\d+)");
        if (at.Success) return $"{at.Groups[1].Value}:{at.Groups[2].Value}";
        return (stack ?? "").Trim().Split('\n')[0].Trim(); // no file names in this build. The method is better than nothing
    }
    /// <summary>.NET ends the program after this, so hold it until one get_state has told the error.</summary>
    void OnUnhandled(object sender, UnhandledExceptionEventArgs e) {
        if (e.ExceptionObject is Exception error) Crashed(error);
        _dying = true;
        if (_connected) _crashRead.Wait(1000);
    }

    // --- The tools ---
    static Tool Make(string about, Func<TakeTurnArgs, object> run, params (string, object)[] args) => new Tool {
        About = about, Run = run, Args = args.ToDictionary(one => one.Item1, one => one.Item2 is IDictionary ? one.Item2 : Json(("type",
            one.Item2 is string ? "string" : one.Item2 is bool ? "boolean" : one.Item2 is int ? "integer" : "number"), ("default", one.Item2))),
    };

    Dictionary<string, Tool> EveryTool() {
        if (!_tools.ContainsKey("reset")) AddTool("reset", "This game has none", _ => Json(("error", "this game has no reset")));
        var all = _tools.Concat(_actions).ToDictionary(one => one.Key, one => one.Value);
        all["reset"] = new Tool { About = _tools["reset"].About, Args = _tools["reset"].Args, Run = Reset };
        all["taketurn.reset"] = Make("reset, by seed", Reset, ("seed", 0));
        all["taketurn.readiness"] = Make("Can it take a reset?", _ => Ready() ? Json(("ready", true)) : Json(("ready", false), ("detail", "loading")));
        all["get_state"] = Make("The game now. describe explains it", _ => Now());
        all["taketurn.state"] = Make("get_state, under state", _ => Json(("state", Now())));
        all["describe"] = Make("What each value and action means", _ => Json(("name", _name), ("version", _version), ("about", About),
            ("actions", Shown(_actions)), ("tools", Shown(_tools)),
            ("profile", new[] { "taketurn.readiness", "taketurn.state", "taketurn.reset" }),
            ("notes", new[] { "State moves between two reads unless the game is paused or over." })));
        all["set_acts"] = Make("Who presses", args => Json(("acts", args["acts"])),
            ("acts", Json(("type", "string"), ("enum", new[] { "driver", "keys", "both" }))));
        return all;
    }
    /// <summary>The state as the last frame left it.</summary>
    Told Now() {
        var state = _last ?? "{}";
        return new Told { Json = $"{state.Substring(0, state.Length - 1)}{(state == "{}" ? "" : ",")}\"crash\":{Write(_crash)}}}" };
    }

    static object Shown(Dictionary<string, Tool> list) =>
        list.ToDictionary(one => one.Key, one => Json(("about", one.Value.About), ("args", one.Value.Args)));
    static object Listed(string name, Tool tool) => Json(("name", name), ("description", tool.About), ("inputSchema", Json(("type", "object"),
        ("properties", tool.Args), ("required", tool.Args.Keys.Where(key => !Part(tool.Args, key).ContainsKey("default"))))));
    /// <summary>Fills in the defaults. Says what is wrong with the arguments, or null when they are right.</summary>
    static string Check(Dictionary<string, object> schemas, TakeTurnArgs args) {
        foreach (var key in schemas.Keys) {
            var schema = Part(schemas, key);
            if (!args.TryGetValue(key, out var given) && !schema.TryGetValue("default", out given)) return $"missing '{key}'";
            args[key] = given;
            var number = given is double || given is float || given is long || given is int ? Convert.ToDouble(given) : double.NaN;
            var kind = given is string ? "string" : given is bool ? "boolean" : given is IList ? "array" : given is IDictionary ? "object" : "number";
            var type = Text(schema, "type") ?? kind;
            if (given == null || type == "integer" ? number != Math.Floor(number) : type != kind) return $"'{key}' must be of type {type}";
            if (schema.TryGetValue("enum", out var words) && !((IEnumerable)words).Cast<object>().Contains(given))
                return $"'{key}' must be one of {string.Join(", ", ((IEnumerable)words).Cast<object>())}";
            if (schema.TryGetValue("minimum", out var least) && number < Convert.ToDouble(least)) return $"'{key}' must be {Write(least)} or more";
            if (schema.TryGetValue("maximum", out var most) && number > Convert.ToDouble(most)) return $"'{key}' must be {Write(most)} or less";
        }
        return null;
    }

    // --- The socket's thread: finding the host ---
    void Run() {
        try {
            while (_title == null) if (_stop.Wait(10)) return; // the game has not made its first frame
            var given = Env("TAKETURN_TTIC_URL"); // the TakeTurn library says where to connect in this way
            if (given != null) { Talk(given, Env("TAKETURN_TTIC_SESSION"), Env("TAKETURN_TTIC_TOKEN")); return; }
            var (me, tries, pause) = (Guid.NewGuid().ToString("N"), 1, 0);
            while (!_stop.Wait(pause)) {
                var found = Find(me, tries);
                pause = 1000; // a command waits three seconds for a game that is looking for its host
                if (Text(found, "error") == "replaced") return; // a newer window of the game has the connection
                if (Text(found, "error") == "ambiguous") { // two windows have the same title, so the host asks for a mark in ours
                    if (SetTitle == null && _mark == "") Log("TakeTurn: another window of this program has the same title. Close it.");
                    _mark = " " + Text(found, "code");
                    pause = SetTitle == null ? 1000 : 250;
                }
                if (Text(found, "url") == null) continue;
                var how = Talk(Text(found, "url"), Text(found, "session"), Text(found, "token"));
                if (how == "refused") return;
                pause = how == "failed" && tries == 3 ? 2000 : 250;
                tries = how == "served" ? 1 : Math.Min(tries + 1, 3);
            }
        } catch (Exception error) { Log($"TakeTurn stopped: {error.GetType().Name}"); } // never the game's problem
    }

    Dictionary<string, object> Find(string me, int tries) {
        var path = $"/connect?name={Uri.EscapeDataString(_name)}&title={Uri.EscapeDataString(_title)}&page={me}&try={tries}&pid={ProcessId()}";
        foreach (var port in Env("TAKETURN_PORT") != null ? new[] { int.Parse(Env("TAKETURN_PORT")) } : Enumerable.Range(47800, 10)) {
            var found = Get(port, path);
            if (found.ContainsKey("url") || found.ContainsKey("error")) return found;
        }
        return Json();
    }
    /// <summary>One GET. Empty when nobody is there, or when the answer is not a JSON object.</summary>
    static Dictionary<string, object> Get(int port, string path) {
        try {
            using var tcp = new TcpClient(AddressFamily.InterNetwork) { ReceiveTimeout = 2 * Step };
            // Windows takes two seconds to say that a port is closed. An open one answers at once.
            if (!tcp.ConnectAsync("127.0.0.1", port).Wait(100)) return Json();
            var ask = Encoding.ASCII.GetBytes($"GET {path} HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nOrigin: http://127.0.0.1\r\n\r\n");
            tcp.GetStream().Write(ask, 0, ask.Length);
            var answer = new StreamReader(tcp.GetStream(), Encoding.UTF8).ReadToEnd(); // HTTP 1.0: the host hangs up after its answer
            return Parse(answer.Substring(answer.IndexOf("\r\n\r\n", StringComparison.Ordinal) + 4));
        } catch (Exception) { return Json(); }
    }

    static string Env(string name) => Environment.GetEnvironmentVariable(name) is { Length: > 0 } value ? value : null;
    // Unity's IL2CPP has no Process class, and .NET Standard has no Environment.ProcessId. So ask the system.
    [DllImport("kernel32")] static extern uint GetCurrentProcessId();
    [DllImport("libc")] static extern int getpid();
    static long ProcessId() => Path.DirectorySeparatorChar == '\\' ? GetCurrentProcessId() : getpid();

    // --- The connection ---
    /// <summary>One connection, from dialing to its end: "served", "failed" or "refused".</summary>
    string Talk(string url, string session, string token) {
        if (!Uri.TryCreate(url, UriKind.Absolute, out var place) || place.Scheme != "ws" || place.Host != "127.0.0.1") return "refused";
        var how = "failed";
        using var socket = _socket = new ClientWebSocket();
        try {
            socket.Options.Proxy = null;
            if (_stop.IsSet || !socket.ConnectAsync(place, CancellationToken.None).Wait(Step)) return how;
            Send(socket, Json(("id", 1), ("method", "taketurn/register"), ("params", Json(("sessionId", session), ("token", token),
                ("protocolVersion", new[] { 1 }), ("application", Json(("name", _name), ("version", _version), ("language", "csharp")))))));
            var until = _clock.ElapsedMilliseconds + Step;
            var next = Hear(socket);
            while (true) {
                if (!_connected && !next.Wait((int)Math.Max(0, until - _clock.ElapsedMilliseconds))) return how;
                if (next.Result == null) break;
                var message = Parse(next.Result);
                next = Hear(socket); // so it also answers the host's pings while a call waits for the game
                if (message.ContainsKey("method")) {
                    if (!message.TryGetValue("id", out var id) || id == null) continue;
                    var crash = _crash;
                    var answer = Answer(message, next);
                    if (answer == null) break;
                    answer["id"] = id;
                    Send(socket, answer);
                    if (crash != null && Text(Part(message, "params"), "name") == "get_state") _crashRead.Set();
                } else if (!_connected && Text(Part(message, "result"), "status") == "registered") {
                    (how, _last, _mark, _connected) = ("served", null, "", true);
                } else if (!_connected) {
                    Log($"TakeTurn: the host refused this game: {Text(Part(message, "error"), "message")}");
                    return Part(message, "error").TryGetValue("code", out var code) && Equals(code, -32600L) ? "refused" : how;
                }
            }
            socket.CloseOutputAsync(WebSocketCloseStatus.NormalClosure, "", CancellationToken.None).Wait(1000);
        } catch (Exception error) { // when the line broke, the game plays on and asks again
            if (socket.State == WebSocketState.Open) Log($"TakeTurn: {error}");
        } finally {
            _connected = false;
            lock (_calls) _calls.RemoveAll(call => !call.Begun);
            _ended = true;
        }
        return how;
    }

    static void Send(ClientWebSocket socket, Dictionary<string, object> message) {
        message["jsonrpc"] = "2.0";
        var bytes = new ArraySegment<byte>(Encoding.UTF8.GetBytes(Write(message)));
        socket.SendAsync(bytes, WebSocketMessageType.Text, true, CancellationToken.None).Wait();
    }
    /// <summary>The next message, or null when the connection ended.</summary>
    static async Task<string> Hear(ClientWebSocket socket) {
        try {
            var whole = new MemoryStream();
            var part = new byte[8192];
            while (true) {
                var got = await socket.ReceiveAsync(new ArraySegment<byte>(part), CancellationToken.None).ConfigureAwait(false);
                if (got.MessageType == WebSocketMessageType.Close) return null;
                whole.Write(part, 0, got.Count);
                if (got.EndOfMessage) return Encoding.UTF8.GetString(whole.ToArray());
            }
        } catch (Exception) { return null; }
    }
    /// <summary>The answer to one message, or null when the connection ended first.</summary>
    Dictionary<string, object> Answer(Dictionary<string, object> message, Task<string> next) {
        Dictionary<string, object> Wrong(int code, string why) => Json(("error", Json(("code", code), ("message", why))));
        var (method, asked) = (Text(message, "method"), Part(message, "params"));
        if (method == "tools/list") return Json(("result", Json(("tools", _all.Select(one => Listed(one.Key, one.Value))))));
        if (method == "resources/list") return Json(("result", Json(("resources", new object[0]))));
        if (method != "tools/call") return Wrong(-32601, $"Method not found: {method}");
        var name = Text(asked, "name") ?? "";
        if (!_all.TryGetValue(name, out var tool)) return Wrong(-32601, $"Tool not found: {name}");
        var args = new TakeTurnArgs();
        foreach (var one in Part(asked, "arguments")) args[one.Key] = one.Value;
        var wrong = Check(tool.Args, args) ?? (name == "taketurn.reset" ? Check(_tools["reset"].Args, args) : null);
        if (wrong != null) return Wrong(-32602, "Invalid params: " + wrong);

        _moved |= name == "move";
        // A look does not wait for the game: it gets the last frame's copy. Only the first one waits until there is one.
        var look = name == "get_state" || name == "taketurn.state";
        if (look && _last == null && _crash == null && InGame(() => null, next) == null) return null;
        var body = look ? Tell(tool.Run(args)) : InGame(() => tool.Run(args), next);
        if (body == null) return null;
        if (name == "taketurn.reset" && body.Error == null) body = Tell(Json(("reset", true)));
        return Json(("result", Json(("content", new[] { Json(("type", "text"), ("text", body.Error ?? body.Json)) }),
            ("structuredContent", body), ("isError", body.Error != null))));
    }
    /// <summary>Has the game's thread do this in its next frame, and waits for the answer.</summary>
    Told InGame(Func<object> run, Task<string> next) {
        var call = new Call { Run = run };
        lock (_calls) _calls.Add(call);
        while (!call.Done.Wait(20)) {
            if (_dying) return Tell(Json(("error", "the game crashed")));
            if (next.IsCompleted && next.Result == null) return null;
        }
        return call.Told;
    }
    static Told Tell(object answer) => answer as Told ?? new Told {
        Json = Write(answer == null ? Json() : answer is IDictionary ? answer : Json(("value", answer))),
        Error = answer is IDictionary map && map.Contains("error") ? $"{map["error"]}" : null,
    };

    // --- JSON. Unity has no System.Text.Json, so here is a small one ---
    static Dictionary<string, object> Json(params (string, object)[] parts) => parts.ToDictionary(one => one.Item1, one => one.Item2);
    static string Text(Dictionary<string, object> from, string key) => from.TryGetValue(key, out var value) ? value as string : null;
    static Dictionary<string, object> Part(Dictionary<string, object> from, string key) =>
        from.TryGetValue(key, out var value) && value is Dictionary<string, object> part ? part : Json();

    static string Write(object value) {
        if (value == null || value is float || value is double || value is decimal) {
            var number = Convert.ToDouble(value ?? double.NaN);
            return double.IsNaN(number) || double.IsInfinity(number) ? "null" : Math.Round(number, 4).ToString("R", CultureInfo.InvariantCulture);
        }
        if (value is Told told) return told.Json;
        if (value is string text) return Quote(text);
        if (value is IDictionary map)
            return "{" + string.Join(",", map.Keys.Cast<object>().Select(key => $"{Quote($"{key}")}:{Write(map[key])}")) + "}";
        if (value is IEnumerable list) return "[" + string.Join(",", list.Cast<object>().Select(Write)) + "]";
        var type = value.GetType();
        if (type.Name.StartsWith("Vector") || type.Name == "Point") return Write(Vector(value, type));
        return value is char || !type.IsPrimitive ? Quote(value.ToString()) : Convert.ToString(value, CultureInfo.InvariantCulture).ToLowerInvariant();
    }
    /// <summary>Every engine has a Vector2 and a Vector3 of its own. Two values are told as x and z, as TakeTurn has them.</summary>
    static object Vector(object value, Type type) {
        const BindingFlags any = BindingFlags.Public | BindingFlags.Instance | BindingFlags.IgnoreCase;
        object Of(string name) => type.GetField(name, any)?.GetValue(value) ?? type.GetProperty(name, any)?.GetValue(value);
        return Of("z") == null ? Json(("x", Of("x")), ("z", Of("y"))) : Json(("x", Of("x")), ("y", Of("y")), ("z", Of("z")));
    }
    static string Quote(string text) =>
        "\"" + Regex.Replace(text, "[\"\\\\\0-\x1f]", one => one.Value[0] < ' ' ? $"\\u{(int)one.Value[0]:x4}" : "\\" + one.Value) + "\"";
    /// <summary>A JSON object. Empty when it is anything else.</summary>
    static Dictionary<string, object> Parse(string text) {
        try {
            var words = Regex.Matches(text, @"""(?:[^""\\]|\\.)*""|[\[\]{}:,]|[^\s\[\]{}:,""]+").Cast<Match>().Select(one => one.Value);
            return Read(new Queue<string>(words)) as Dictionary<string, object> ?? Json();
        } catch (Exception) { return Json(); }
    }

    static object Read(Queue<string> words) {
        var word = words.Dequeue();
        if (word == "{" || word == "[") {
            var (map, list) = (Json(), new List<object>());
            while (words.Peek() != "}" && words.Peek() != "]") {
                var one = Read(words);
                if (words.Peek() == ":") { words.Dequeue(); map[(string)one] = Read(words); } else list.Add(one);
                if (words.Peek() == ",") words.Dequeue();
            }
            words.Dequeue();
            return word == "{" ? (object)map : list;
        }
        if (word[0] == '"') return Regex.Unescape(word.Substring(1, word.Length - 2)); // the same escapes as in JSON
        if (word == "null" || word == "true" || word == "false") return word == "null" ? (object)null : word == "true";
        if (long.TryParse(word, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out var whole)) return whole;
        return double.Parse(word, NumberStyles.Float, CultureInfo.InvariantCulture);
    }
}
