using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using System.Threading.Tasks;
using Microsoft.Web.WebView2.Core;

namespace TakeTurn.Window
{
    /// <summary>The way into a game that cannot open a socket, by protocol/field-link.md. It hears the lines that the game prints for us, and
    /// puts the host's requests into the game's text field. It does that and nothing else: the host cannot send a script or a command of DevTools.
    /// The rules (which frame is the game, what to send, when again) are the host's, in field.py.</summary>
    internal sealed class Look
    {
        public const string Root = "root";
        private const string Prefix = "taketurn/field/1 ";
        private const string Any = "taketurn/field/";
        private const int Most = 1024 * 1024;  // bytes, one line, by the protocol

        // The two functions that we run in a page, in a world of their own beside its code. To look and to insert is one step in the first
        private const string Insert = @"(text, name) => {
  const marks = ['name', 'id', 'data-taketurn-field', 'aria-label', 'placeholder'];
  const ours = (one) => (one.tagName === 'TEXTAREA' || one.tagName === 'INPUT' && one.type === 'text')
    && !one.readOnly && !one.disabled && marks.some((mark) => one.getAttribute(mark) === name);
  let one = document.activeElement;
  while (one?.shadowRoot?.activeElement) one = one.shadowRoot.activeElement;
  if (!one || !ours(one)) return [...document.querySelectorAll('input, textarea')].some(ours) ? 'elsewhere' : 'none';
  if (!document.hasFocus()) return 'elsewhere';
  one.select();
  document.execCommand('insertText', false, text);
  return one.value === '' || one.value === text ? 'in' : 'cut';
}";
        private const string Focused = "() => document.hasFocus()";

        private static readonly string[] Events =
        {
            "Page.frameAttached", "Page.frameNavigated", "Page.frameDetached", "Runtime.executionContextCreated", "Runtime.executionContextDestroyed",
            "Runtime.executionContextsCleared", "Runtime.consoleAPICalled", "Target.attachedToTarget", "Target.detachedFromTarget",
        };

        private readonly CoreWebView2 web;
        private readonly Channel host;
        private readonly Dictionary<string, int> worlds = new Dictionary<string, int>();  // where our functions run: session and frame
        private readonly HashSet<string> sessions = new HashSet<string>();  // the frames and workers that we look into
        private readonly List<Action> undo = new List<Action>();
        private bool on;
#if TRIAL
        public bool Pretend;  // a test's click between the look and the insert
#endif

        public Look(CoreWebView2 web, Channel host)
        {
            this.web = web;
            this.host = host;
        }

        public async Task Begin()
        {
            if (on) return;
            on = true;
            sessions.Add(Root);
            foreach (string name in Events)
            {
                var receiver = web.GetDevToolsProtocolEventReceiver(name);
                void Heard(object _, CoreWebView2DevToolsProtocolEventReceivedEventArgs args) => Hear(name, args);
                receiver.DevToolsProtocolEventReceived += Heard;
                undo.Add(() => receiver.DevToolsProtocolEventReceived -= Heard);
            }
            await Into(Root);
        }

        /// <summary>Look away, at once: the window goes to a page that is none of our business.</summary>
        public void End()
        {
            if (!on) return;
            on = false;
            foreach (var one in undo) one();
            undo.Clear();
            foreach (string session in sessions.Where(one => one != Root)) Tell(Root, "Target.detachFromTarget", ("sessionId", session));
            sessions.Clear();
            worlds.Clear();
            Tell(Root, "Target.setAutoAttach", ("autoAttach", false), ("waitForDebuggerOnStart", false), ("flatten", true));
            Tell(Root, "Runtime.disable");
            Tell(Root, "Emulation.setFocusEmulationEnabled", ("enabled", false));
            Tell(Root, "Page.disable");
        }

        /// <summary>A page, or a frame with a process of its own.</summary>
        private async Task Into(string session)
        {
            Tell(session, "Page.enable");
            var found = await Call(session, "Page.getFrameTree");
            if (!on || !sessions.Contains(session)) return;
            host.Tell("frames", ("session", session), ("tree", Tree((Dictionary<string, object>)found["frameTree"], 0)));  // first: what comes next names these frames
            Tell(session, "Emulation.setFocusEmulationEnabled", ("enabled", true));  // a game often stops when another window is in front
            Tell(session, "Runtime.enable");  // it also says again what was printed before we came
            Tell(session, "Target.setAutoAttach", ("autoAttach", true), ("waitForDebuggerOnStart", false), ("flatten", true));
        }

        private static Dictionary<string, object> Tree(Dictionary<string, object> tree, int deep)
        {
            var made = new Dictionary<string, object> { ["frame"] = Frame((Dictionary<string, object>)tree["frame"]) };
            if (deep < 32 && tree.TryGetValue("childFrames", out object inside))
                made["childFrames"] = ((List<object>)inside).Select(one => (object)Tree((Dictionary<string, object>)one, deep + 1)).ToList();
            return made;
        }

        /// <summary>A frame as the host needs it. Of its address, only the site.</summary>
        private static Dictionary<string, object> Frame(Dictionary<string, object> frame)
        {
            var made = new Dictionary<string, object> { ["id"] = frame["id"], ["url"] = Site(frame["url"] as string ?? "") };
            if (frame.TryGetValue("parentId", out object parent)) made["parentId"] = parent;
            return made;
        }

        private static string Site(string address)
        {
            bool blob = address.StartsWith("blob:", StringComparison.Ordinal);
            string origin = Address.Origin(blob ? address.Substring(5) : address);
            if (origin != "") return (blob ? "blob:" : "") + origin + "/";
            return blob ? "blob:" : address.StartsWith("about:", StringComparison.Ordinal) ? "about:" : "";
        }

        private void Hear(string name, CoreWebView2DevToolsProtocolEventReceivedEventArgs args)
        {
            string text = args.ParameterObjectAsJson, session = string.IsNullOrEmpty(args.SessionId) ? Root : args.SessionId;
            if (!on || !sessions.Contains(session)) return;
            bool line = name == "Runtime.consoleAPICalled";
            if (line && (text.IndexOf(Any, StringComparison.Ordinal) < 0 || text.Length > 7 * Most)) return;  // what else a page prints is not for us
            try
            {
                var said = Json.Object(text);
                var kept = new Dictionary<string, object>();
                switch (name)
                {
                    case "Runtime.consoleAPICalled":
                        var all = (List<object>)said["args"];
                        if (all.Count != 1 || !(all[0] is Dictionary<string, object> one) || !one.TryGetValue("value", out object value)
                            || !(value is string words) || !words.StartsWith(Any, StringComparison.Ordinal)) return;
                        if (words.Length > Most || Encoding.UTF8.GetByteCount(words) > Most) { Log.Say("a line of more than 1 MB"); return; }
                        kept["args"] = new List<object> { new Dictionary<string, object> { ["type"] = "string", ["value"] = words } };
                        kept["executionContextId"] = said["executionContextId"];
                        break;
                    case "Page.frameNavigated":
                        kept["frame"] = Frame((Dictionary<string, object>)said["frame"]);
                        worlds.Remove(session + " " + ((Dictionary<string, object>)said["frame"])["id"]);
                        break;
                    case "Runtime.executionContextCreated":
                        var context = (Dictionary<string, object>)said["context"];
                        kept["context"] = new Dictionary<string, object> { ["id"] = context["id"], ["auxData"] = context.TryGetValue("auxData", out object aux) ? aux : new Dictionary<string, object>() };
                        break;
                    case "Runtime.executionContextsCleared":
                        Forget(session);
                        break;
                    case "Target.attachedToTarget":
                        var info = (Dictionary<string, object>)said["targetInfo"];
                        string its = (string)said["sessionId"], kind = info["type"] as string;
                        if (kind != "iframe" && kind != "worker") { Tell(session, "Target.detachFromTarget", ("sessionId", its)); return; }
                        kept["sessionId"] = its;
                        kept["targetInfo"] = new Dictionary<string, object> { ["type"] = kind, ["targetId"] = info["targetId"] };
                        break;
                    case "Target.detachedFromTarget":
                        kept["sessionId"] = said["sessionId"];
                        sessions.Remove((string)said["sessionId"]);
                        Forget((string)said["sessionId"]);
                        break;
                    default:  // numbers and names of frames, and no address
                        kept = said;
                        break;
                }
                host.Tell("page", ("method", name), ("session", session), ("params", kept));
            }
            catch (Exception error) when (error is FormatException || error is KeyNotFoundException || error is InvalidCastException)
            {
                Log.Say(name, error);
            }
        }

        private void Forget(string session)
        {
            foreach (string one in worlds.Keys.Where(one => one.StartsWith(session + " ", StringComparison.Ordinal)).ToList()) worlds.Remove(one);
        }

        /// <summary>The host's yes or no to a frame or a worker that came.</summary>
        public async Task Child(string session, string parent, string kind)
        {
            if (!on || string.IsNullOrEmpty(session) || session == Root) return;
            if (kind == "frame")
            {
                sessions.Add(session);
                await Into(session);
            }
            else if (kind == "worker")
            {
                sessions.Add(session);
                Tell(session, "Runtime.enable");
                Tell(session, "Target.setAutoAttach", ("autoAttach", true), ("waitForDebuggerOnStart", false), ("flatten", true));
            }
            else
            {
                sessions.Remove(session);
                Tell(parent ?? Root, "Target.detachFromTarget", ("sessionId", session));
            }
        }

        /// <summary>A request of the host's, and nothing that is not one.</summary>
        public static bool IsRequest(string text) =>
            text != null && text.StartsWith(Prefix + "{", StringComparison.Ordinal) && text.Length <= Most && Encoding.UTF8.GetByteCount(text) <= Most && !text.Any(one => one < ' ');

        /// <summary>Into the marked field, when that one has the focus.</summary>
        public async Task<string> Mark(string session, string frame, string text)
        {
            if (!on || !sessions.Contains(session)) return "gone";
            return await Run(session, frame, Insert, text, "taketurn-field") as string ?? "gone";
        }

        /// <summary>As if typed, into what has the focus in one of these frames. The browser gives the text to that frame's process alone.</summary>
        public async Task<string> Type(IEnumerable<(string session, string frame)> its, string text, Func<bool> still)
        {
            foreach (var (session, frame) in its)
            {
                if (session == Root || !on || !sessions.Contains(session)) continue;
                try
                {
                    bool has = await Run(session, frame, Focused) is true;
#if TRIAL
                    has |= Pretend;
#endif
                    if (!has) continue;
                    if (!still()) return "held";
                    await Call(session, "Input.insertText", ("text", text));
                    return "in";
                }
                catch (Exception error) when (IsBrowsers(error)) { worlds.Remove(session + " " + frame); }  // that frame loads again
            }
            return "elsewhere";
        }

        private async Task<object> Run(string session, string frame, string code, params string[] given)
        {
            string where = session + " " + frame;
            if (!worlds.TryGetValue(where, out int world))
            {
                var made = await Call(session, "Page.createIsolatedWorld", ("frameId", frame), ("worldName", "taketurn"));
                worlds[where] = world = Convert.ToInt32(made["executionContextId"]);
            }
            try
            {
                var said = await Call(session, "Runtime.callFunctionOn", ("functionDeclaration", code), ("executionContextId", (double)world), ("returnByValue", true),
                    ("arguments", given.Select(one => (object)new Dictionary<string, object> { ["value"] = one }).ToList()));
                return ((Dictionary<string, object>)said["result"]).TryGetValue("value", out object value) ? value : null;
            }
            catch (Exception error) when (IsBrowsers(error))
            {
                worlds.Remove(where);
                throw;
            }
        }

        public static bool IsBrowsers(Exception error) => error is System.Runtime.InteropServices.COMException || error is ArgumentException
            || error is InvalidOperationException || error is KeyNotFoundException || error is FormatException;

        private async Task<Dictionary<string, object>> Call(string session, string method, params (string, object)[] what)
        {
            var given = new Dictionary<string, object>();
            foreach (var (name, value) in what) given[name] = value;
            return await Raw(session, method, Json.Write(given));
        }

#if TRIAL
        public
#else
        private
#endif
        async Task<Dictionary<string, object>> Raw(string session, string method, string given)
        {
            string said = session == Root ? await web.CallDevToolsProtocolMethodAsync(method, given) : await web.CallDevToolsProtocolMethodForSessionAsync(session, method, given);
            return Json.Object(said);
        }

        /// <summary>Say it, and wait for no answer.</summary>
        private async void Tell(string session, string method, params (string, object)[] what)
        {
            try { await Call(session, method, what); }
            catch (Exception error) when (IsBrowsers(error)) { Log.Say(method, error); }  // that frame is gone
        }
    }
}
