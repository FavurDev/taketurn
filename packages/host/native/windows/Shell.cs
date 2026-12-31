using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace TakeTurn.Window
{
    /// <summary>One window for one site: the page, and our bar under it. It knows no game. The host says what to open, and hears of each page,
    /// by its site only. The window itself holds back while the page is not the game's: at another site, while signing in, and with a second window open.</summary>
    internal sealed class Shell : Form
    {
        // The game goes on while another window covers it, as in the host's Chrome. The colors are those of any screen, for a film
        private const string Flags = "--disable-backgrounding-occluded-windows --disable-renderer-backgrounding --disable-features=CalculateNativeWinOcclusion --force-color-profile=srgb";
        private static readonly Color Ground = Color.FromArgb(0x0c, 0x16, 0x23);

        private readonly Channel host;
        private readonly string mode, url, home;  // mode: socket, field or signin
        private readonly WebView2 view = new WebView2 { DefaultBackgroundColor = Ground, AccessibleName = "Game", TabIndex = 0 };
        private readonly Bar bar = new Bar { TabIndex = 1 };
        private readonly List<Popup> popups = new List<Popup>();
        private CoreWebView2Environment environment;
        private Look look;
        private Profile profile;
        private ulong navigation, loaded;  // the newest one that began, and the newest one that brought a page
        private int page;  // one more for each load. The host names it in each request, and an old one does nothing
        private bool leaving, elsewhere = true, clearing, front, closing, barHas;
        private FormWindowState wasState;
        private int browser;

        public int Code { get; private set; }

        public Shell(Channel host, Ask ask)
        {
            this.host = host;
            mode = ask.Text("mode");
            url = ask.Text("url");
            home = Address.Origin(url);
            front = ask.Yes("front");
            if (mode != "socket" && mode != "field" && mode != "signin" || home == "" || ask.Text("origin") != home || !Address.May(url, home)) throw new Refusal("address");
            bar.Origin = home;
            BackColor = Ground;
            Icon = Mark();
            AutoScaleMode = AutoScaleMode.None;
            Controls.Add(view);
            Controls.Add(bar);
            Name_();
            float part = DeviceDpi / 96f;
            Rectangle room = Screen.FromPoint(Cursor.Position).WorkingArea;
            MinimumSize = new Size((int)(336 * part), (int)(300 * part));
            Size = new Size(Math.Min(room.Width, (int)(1296 * part)), Math.Min(room.Height, (int)(860 * part)));
            StartPosition = FormStartPosition.Manual;
            Location = new Point(room.X + (room.Width - Width) / 2, room.Y + (room.Height - Height) / 2);
#if TRIAL
            if (ask.Number("x") != -1) Location = new Point(ask.Number("x"), ask.Number("y"));
#endif
            ActiveControl = view;
            bar.Changed += Lay;
            bar.Clear += Clear;
            bar.Loud = ask.Yes("sound");
            bar.Sound += () =>
            {
                Hush();
                if (!bar.IsOpen) view.Focus();  // whoever turned the sound on wants the game, and nobody plays while the bar has the focus
            };
        }

        protected override bool ShowWithoutActivation => !front;

        // Opening

        public async Task<Dictionary<string, object>> Open(string root, string name, int patience, string runtime)
        {
            profile = await Profile.Take(root, name, home, patience);
            profile.Fits(runtime);
            var options = new CoreWebView2EnvironmentOptions(Flags) { ExclusiveUserDataFolderAccess = true, IsCustomCrashReportingEnabled = true, AreBrowserExtensionsEnabled = false };
            environment = await CoreWebView2Environment.CreateAsync(null, profile.Folder, options);
            if (!string.Equals(environment.UserDataFolder.TrimEnd('\\'), profile.Folder.TrimEnd('\\'), StringComparison.OrdinalIgnoreCase)) throw new Refusal("profile");  // a policy sends it elsewhere
            Show();
            await view.EnsureCoreWebView2Async(environment);
            var web = view.CoreWebView2;
            browser = (int)web.BrowserProcessId;
            Settle(web);
            web.IsMuted = !bar.Loud;  // before the page is there
            web.NavigationStarting += Starting;
            web.ContentLoading += (_, args) => { page++; loaded = args.NavigationId; leaving = args.NavigationId != navigation; Tell("loading"); };
            web.SourceChanged += (_, __) => Tell("moved");
            web.NavigationCompleted += Arrived;
            web.DocumentTitleChanged += (_, __) => Name_();
            web.NewWindowRequested += Second;
            web.WindowCloseRequested += (_, __) => Close();
            web.ProcessFailed += Failed;
            web.ContainsFullScreenElementChanged += (_, __) => Whole(web.ContainsFullScreenElement);
            view.KeyDown += (_, args) => { if (args.KeyCode == Keys.F6 && bar.Visible) { args.Handled = true; bar.SelectNextControl(null, true, true, true, false); } };
            look = new Look(web, host);
            web.Navigate(url);
            if (front) view.Focus();
            Watch();
            return new Dictionary<string, object> { ["window"] = Handle.ToInt64(), ["game"] = view.Handle.ToInt64(), ["pid"] = Process.GetCurrentProcess().Id, ["browser"] = browser, ["runtime"] = runtime };
        }

        private void Hush()
        {
            if (view.CoreWebView2 != null) view.CoreWebView2.IsMuted = !bar.Loud;
            foreach (var one in popups) one.Hush(!bar.Loud);
        }

        /// <summary>What a page may do here, in the game's window and in one that it opens. The browser says honestly what it is.</summary>
        internal static void Settle(CoreWebView2 web)
        {
            web.Settings.AreHostObjectsAllowed = false;
            web.Settings.IsWebMessageEnabled = false;
            web.Settings.AreDevToolsEnabled = false;
            web.Settings.IsPasswordAutosaveEnabled = false;
            web.Settings.IsGeneralAutofillEnabled = false;
            web.Settings.IsStatusBarEnabled = false;
            web.Settings.IsSwipeNavigationEnabled = false;
        }

        private void Starting(object _, CoreWebView2NavigationStartingEventArgs args)
        {
            if (!Address.May(args.Uri, home) && !(clearing && args.Uri == "about:blank"))
            {
                args.Cancel = true;
                host.Tell("refused", ("origin", Address.Origin(args.Uri)));
                return;
            }
            leaving = true;
            navigation = args.NavigationId;
            if (Address.Origin(args.Uri) != home || Address.SignsIn(args.Uri, url)) look?.End();  // before anything of that page is there
            Tell("leaving");
        }

        private void Arrived(object _, CoreWebView2NavigationCompletedEventArgs args)
        {
            if (args.NavigationId != navigation) return;  // a newer one took its place, or we refused it
            leaving = false;
            if (loaded != navigation) Tell("stayed");  // such as a download: the page before it is still there
            else if (args.IsSuccess || args.HttpStatusCode >= 400) Tell("shown", args.IsSuccess ? null : "HTTP " + args.HttpStatusCode);  // a site may serve its game that way
            else Tell("failed", args.WebErrorStatus.ToString());
        }

        /// <summary>The host hears which site the window shows, and never the whole address.</summary>
        private void Tell(string how, string error = null)
        {
            if (closing) return;
            string at = view.CoreWebView2.Source, origin = Address.Origin(at);
            bool signs = Address.SignsIn(at, url);
            elsewhere = origin != home || signs;
            if (elsewhere) look?.End();
            Name_();
            host.Tell("shows", ("page", page), ("how", how), ("leaving", leaving), ("origin", origin), ("signs", signs), ("popups", popups.Count), ("bar", barHas), ("clearing", clearing), ("error", error));
        }

        private void Name_()
        {
            var web = view.CoreWebView2;
            string at = web?.Source ?? "", origin = Address.Origin(at), title = web == null ? "" : Address.Title(web.DocumentTitle, at);
            Text = string.Join(" | ", new[] { "TakeTurn", origin == "" ? "Starting" : origin, mode == "signin" ? "Sign in" : "", title }.Where(one => one != ""));
        }

        /// <summary>A page may open a second window, most often to sign in. We look into none, and the game waits until it is closed.</summary>
        private async void Second(object _, CoreWebView2NewWindowRequestedEventArgs args)
        {
            args.Handled = true;
            if (!args.IsUserInitiated || closing || clearing || popups.Count >= 4 || args.Uri != "" && !Address.May(args.Uri, home)) return;  // as a browser holds back what nobody clicked
            var hold = args.GetDeferral();
            Popup made = null;
            try
            {
                made = new Popup(home, args.WindowFeatures, this);
                popups.Add(made);
                Tell("popup");
                made.FormClosed += (__, ___) => { popups.Remove(made); if (!closing) Tell("popup"); };
                args.NewWindow = await made.Open(environment, front, Second, () => !bar.Loud);
            }
            catch (Exception error) when (Look.IsBrowsers(error) || error is ObjectDisposedException)
            {
                Log.Say("a second window", error);
                made?.Close();
            }
            finally { hold.Complete(); }
        }

        private void Failed(object _, CoreWebView2ProcessFailedEventArgs args)
        {
            Log.Say("a process of the browser ended: " + args.ProcessFailedKind);
            if (closing) return;
            if (args.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited)
            {
                host.Tell("ended", ("what", "browser"));
                Code = 3;
                BeginInvoke(new Action(Close));
            }
            else if (args.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited)
            {
                look?.End();
                page++;
                host.Tell("ended", ("what", "page"));
            }
        }

        // The look of it

        private void Lay()
        {
            if (WindowState == FormWindowState.Minimized || ClientSize.Width == 0) return;
            int foot = bar.Visible ? Math.Min(bar.High(ClientSize.Width, ClientSize.Height), ClientSize.Height) : 0;
            view.SetBounds(0, 0, ClientSize.Width, ClientSize.Height - foot);
            bar.SetBounds(0, ClientSize.Height - foot, ClientSize.Width, foot);
        }

        protected override void OnLayout(LayoutEventArgs args)
        {
            base.OnLayout(args);
            Lay();
        }

        private void Whole(bool on)
        {
            if (on == !bar.Visible) return;
            if (on)
            {
                wasState = WindowState;
                bar.Visible = false;
                WindowState = FormWindowState.Normal;
                FormBorderStyle = FormBorderStyle.None;
                WindowState = FormWindowState.Maximized;
            }
            else
            {
                WindowState = FormWindowState.Normal;
                FormBorderStyle = FormBorderStyle.Sizable;
                WindowState = wasState;
                bar.Visible = true;
            }
            Lay();
        }

        /// <summary>Whoever reads or uses our bar does not play. ActiveControl also tells it while another window is in front.</summary>
        protected override void UpdateDefaultButton()
        {
            base.UpdateDefaultButton();  // it runs each time that another control of the window gets the focus
            Watch();
        }

        private void Watch()
        {
            bool has = bar.Visible && (bar.IsOpen || ActiveControl != null && (ActiveControl == bar || bar.Contains(ActiveControl)));
            if (has == barHas) return;
            barHas = has;
            if (view.CoreWebView2 != null) Tell("bar");
        }

        private static Icon Mark()
        {
            using (var picture = new Bitmap(64, 64))
            using (var g = Graphics.FromImage(picture))
            using (var mint = new SolidBrush(Color.FromArgb(0x7d, 0xf9, 0xa3)))
            using (var orange = new SolidBrush(Color.FromArgb(0xff, 0x7a, 0x45)))
            {
                g.SmoothingMode = SmoothingMode.AntiAlias;
                g.FillPolygon(mint, new[] { new PointF(5, 7), new PointF(39, 7), new PointF(39, 18), new PointF(27.5f, 18), new PointF(27.5f, 41), new PointF(16.5f, 41), new PointF(16.5f, 18), new PointF(5, 18) });
                g.FillPolygon(orange, new[] { new PointF(25, 46), new PointF(36.5f, 46), new PointF(36.5f, 23), new PointF(47.5f, 23), new PointF(47.5f, 46), new PointF(59, 46), new PointF(59, 57), new PointF(25, 57) });
                return Icon.FromHandle(picture.GetHicon());
            }
        }

        // What the host asks for

        /// <summary>Why nothing goes into the game now. Null when it may.</summary>
        private string Held(Ask ask)
        {
            if (mode != "field") return "mode";
            if (ask.Late) return "late";
            if (closing || clearing || leaving || ask.Number("page") != page) return "left";
            if (elsewhere || popups.Count > 0) return "held";
            return barHas ? "bar" : null;
        }

        public async Task Do(Ask ask)
        {
            switch (ask.Do)
            {
                case "look":
                    if (mode != "field" || closing || clearing || leaving || elsewhere || ask.Number("page") != page) { host.Answer(ask, ("said", "gone")); return; }
                    await look.Begin();
                    host.Answer(ask, ("said", "ok"));
                    break;
                case "child":
                    if (mode == "field") await look.Child(ask.Text("session"), ask.Text("parent"), ask.Text("kind"));
                    host.Answer(ask, ("said", "ok"));
                    break;
                case "insert":
                case "type":
                    string text = ask.Text("text");
                    if (!Look.IsRequest(text)) { host.Answer(ask, ("said", "no request")); return; }
                    if (Held(ask) is string why) { host.Answer(ask, ("said", why)); return; }
                    string said;
                    try
                    {
                        if (ask.Do == "insert") said = await look.Mark(ask.Text("session"), ask.Text("frame"), text);
                        else
                            said = await look.Type(((ask.Said["frames"] as List<object>) ?? new List<object>()).OfType<List<object>>().Where(one => one.Count == 2)
                                .Select(one => (one[0] as string, one[1] as string)).ToList(), text, () => Held(ask) == null);
                    }
                    catch (Exception error) when (Look.IsBrowsers(error)) { said = "gone"; }
                    host.Answer(ask, ("said", said));
                    break;
                case "surface":
                    Rectangle game = RectangleToClient(view.RectangleToScreen(view.ClientRectangle));
                    host.Answer(ask, ("game", new List<object> { game.X, game.Y, game.Width, game.Height }), ("inside", new List<object> { ClientSize.Width, ClientSize.Height }), ("title", view.CoreWebView2.DocumentTitle),
                        ("window", Text), ("processes", environment.GetProcessInfos().Select(one => (object)one.ProcessId).ToList()), ("small", WindowState == FormWindowState.Minimized));
                    break;
                case "close":
                    Close();
                    break;
#if TRIAL
                case "devtools":  // the tests play the player and the page with it. No such word is in the build that we ship
                    try { host.Answer(ask, ("result", await look.Raw(ask.Text("session") ?? Look.Root, ask.Text("method"), ask.Text("params")))); }
                    catch (Exception error) when (Look.IsBrowsers(error)) { host.Answer(ask, ("error", error.GetType().Name + " " + error.Message)); }
                    break;
                case "bar": host.Answer(ask, ("bar", bar.Seen()), ("muted", new[] { view.CoreWebView2.IsMuted }.Concat(popups.Select(one => one.Muted)).Select(one => (object)one).ToList()), ("inside", new List<object> { ClientSize.Width, ClientSize.Height }), ("shown", bar.Visible), ("title", Text)); break;
                case "size": Size = new Size(ask.Number("wide") + Width - ClientSize.Width, ask.Number("high") + Height - ClientSize.Height); Lay(); host.Answer(ask, ("inside", new List<object> { ClientSize.Width, ClientSize.Height })); break;
                case "pretend": look.Pretend = ask.Yes("on"); host.Answer(ask, ("said", "ok")); break;
                case "small": WindowState = ask.Yes("on") ? FormWindowState.Minimized : FormWindowState.Normal; host.Answer(ask, ("said", "ok")); break;
                case "whole": Whole(ask.Yes("on")); host.Answer(ask, ("said", "ok")); break;
                case "gamefocus": ActiveControl = view; host.Answer(ask, ("said", "ok")); break;
                case "popups": host.Answer(ask, ("titles", popups.Select(one => (object)one.Text).ToList())); break;
                case "popup": popups[0].Raw(ask, host); break;
#endif
                default:
                    host.Answer(ask, ("error", "unknown"));
                    break;
            }
        }

        /// <summary>The player's own yes, from the bar. The browser itself removes what it keeps, so no file is taken away under it.</summary>
        private async void Clear()
        {
            clearing = true;
            look?.End();
            Tell("clearing");
            foreach (var one in popups.ToList()) one.Close();
            bool worked = false;
            try
            {
                var web = view.CoreWebView2;
                var left = new TaskCompletionSource<bool>();
                void Left(object _, CoreWebView2NavigationCompletedEventArgs __) => left.TrySetResult(true);
                web.NavigationCompleted += Left;
                web.Navigate("about:blank");  // else the page may write its files once more
                await Task.WhenAny(left.Task, Task.Delay(5000));
                web.NavigationCompleted -= Left;
                await web.Profile.ClearBrowsingDataAsync();
                worked = true;
            }
            catch (Exception error) when (Look.IsBrowsers(error)) { Log.Say("clearing", error); }
            if (closing) return;
            clearing = false;
            bar.Cleared(worked);
            host.Tell("cleared", ("worked", worked));
            view.CoreWebView2.Navigate(url);
        }

        // The end

        protected override void OnFormClosing(FormClosingEventArgs args)
        {
            base.OnFormClosing(args);
            if (closing) return;
            closing = true;
            args.Cancel = true;  // the window goes when the browser has written all it knows
            host.Tell("closing");
            look?.End();
            Visible = false;
            Finish();
        }

        private const int Patience = 9000;  // ms. The host waits a little longer, and then ends us

        /// <summary>Every process of our browser, its first one first. We hold each one, so a number that Windows gives away again is no trouble.</summary>
        private List<(Process process, string kind)> Family()
        {
            var all = new List<(Process, string)>();
            if (browser == 0) return all;
            var numbers = new List<(int, string)> { (browser, "Browser") };
            try { numbers.AddRange(environment.GetProcessInfos().Where(one => one.ProcessId != browser).Select(one => (one.ProcessId, one.Kind.ToString()))); }
            catch (Exception error) when (Look.IsBrowsers(error)) { Log.Say("closing", error); }
            foreach (var (number, kind) in numbers)
            {
                try
                {
                    var one = Process.GetProcessById(number);
                    _ = one.Handle;
                    all.Add((one, kind));
                }
                catch (Exception error) when (error is ArgumentException || error is InvalidOperationException || error is System.ComponentModel.Win32Exception) { }  // it is gone
            }
            return all;
        }

        public async void Finish()
        {
            foreach (var one in popups.ToList()) one.Close();
            var family = Family();  // one of them writes what the site keeps, so wait for all
            var began = Stopwatch.StartNew();
            try { view.Dispose(); }
            catch (Exception error) when (Look.IsBrowsers(error)) { Log.Say("closing", error); }
            var gone = new List<string>();
            while (family.Count > 0 && began.ElapsedMilliseconds < Patience)
            {
                foreach (var one in family.Where(one => one.process.HasExited).ToList())
                {
                    gone.Add(one.kind + " " + began.ElapsedMilliseconds);
                    family.Remove(one);
                }
                if (family.Count > 0) await Task.Delay(20);
            }
            if (began.ElapsedMilliseconds > 2000) Log.Say("the browser was slow to close, in ms: " + string.Join(", ", gone));
            if (family.Count > 0)
            {
                Log.Say("the browser did not close: " + string.Join(", ", family.Select(one => one.kind)));
                Code = 4;
            }
            profile?.Dispose();
            Application.ExitThread();
        }
    }

    /// <summary>A second window that the page opened. The host cannot ask anything of it, and nothing looks into it.</summary>
    internal sealed class Popup : Form
    {
        private readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };
        private readonly string home;
        private bool front;

        public Popup(string home, CoreWebView2WindowFeatures wants, Form owner)
        {
            this.home = home;
            Icon = owner.Icon;
            AutoScaleMode = AutoScaleMode.None;
            float part = owner.DeviceDpi / 96f;
            Rectangle room = Screen.FromControl(owner).WorkingArea;
            int wide = wants.HasSize ? (int)wants.Width : 520, high = wants.HasSize ? (int)wants.Height : 720;
            ClientSize = new Size(Math.Min(room.Width, (int)(Math.Max(360, wide) * part)), Math.Min(room.Height - (int)(40 * part), (int)(Math.Max(300, high) * part)));
            StartPosition = FormStartPosition.Manual;
            Location = new Point(owner.Left + Math.Max(0, (owner.Width - Width) / 2), owner.Top + Math.Max(0, (owner.Height - Height) / 2));
            Text = "TakeTurn | A window that the page opened";
            Controls.Add(view);
        }

        protected override bool ShowWithoutActivation => !front;

        public async Task<CoreWebView2> Open(CoreWebView2Environment environment, bool front, EventHandler<CoreWebView2NewWindowRequestedEventArgs> second, Func<bool> muted)
        {
            this.front = front;
            Show();
            await view.EnsureCoreWebView2Async(environment);
            var web = view.CoreWebView2;
            Shell.Settle(web);
            web.IsMuted = muted();
            web.NavigationStarting += (_, args) => { if (!Address.May(args.Uri, home)) args.Cancel = true; };
            void Name_()
            {
                string origin = Address.Origin(web.Source);
                Text = "TakeTurn | " + (origin == "" ? "" : origin + " | ") + "A window that the page opened";
            }
            web.SourceChanged += (_, __) => Name_();
            web.NewWindowRequested += second;
            web.WindowCloseRequested += (_, __) => Close();
            return web;
        }

        public void Hush(bool muted)
        {
            if (view.CoreWebView2 != null) view.CoreWebView2.IsMuted = muted;
        }

        protected override void OnFormClosed(FormClosedEventArgs args)
        {
            view.Dispose();
            base.OnFormClosed(args);
        }

#if TRIAL
        public bool Muted => view.CoreWebView2.IsMuted;

        public async void Raw(Ask ask, Channel host)
        {
            try { host.Answer(ask, ("result", Json.Object(await view.CoreWebView2.CallDevToolsProtocolMethodAsync(ask.Text("method"), ask.Text("params"))))); }
            catch (Exception error) when (Look.IsBrowsers(error)) { host.Answer(ask, ("error", error.Message)); }
        }
#endif
    }
}
