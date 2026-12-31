using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

namespace TakeTurn.Window
{
    /// <summary>The game's window of taketurn-host. The host starts it and holds both of its pipes. It takes no words on its command line, listens on
    /// no port, and ends with the host.</summary>
    internal static class Program
    {
        private const int Busy = 256;  // questions that wait for the window. More, and it hangs
        private static Channel host;
        private static Shell shell;
        private static Form pump;  // the messages of this thread, before there is a window
        private static string root, runtime;
        private static int waiting;

        [STAThread]
        private static int Main()
        {
            if (!Console.IsInputRedirected || !Console.IsOutputRedirected)
            {
                MessageBox.Show("This is a part of TakeTurn, and taketurn-host starts it. To open a game: taketurn-host open", "TakeTurn");
                return 2;
            }
            // Each of these would change the browser from outside: its flags, its folder, or which one it is
            foreach (string name in Environment.GetEnvironmentVariables().Keys.Cast<string>().Where(one => one.StartsWith("WEBVIEW2_", StringComparison.OrdinalIgnoreCase)).ToList())
                Environment.SetEnvironmentVariable(name, null);
            Together.Begin();
            SetCurrentProcessExplicitAppUserModelID("TakeTurn.Host.Window");
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            Application.ThreadException += (_, args) => Broke(args.Exception);
            AppDomain.CurrentDomain.UnhandledException += (_, args) => Log.Say("stopped", args.ExceptionObject as Exception ?? new Exception());
            pump = new Form { ShowInTaskbar = false };
            _ = pump.Handle;
            host = new Channel();
            host.Listen(ask =>
            {
                if (System.Threading.Interlocked.Increment(ref waiting) > Busy)
                {
                    System.Threading.Interlocked.Decrement(ref waiting);
                    host.Answer(ask, ("error", "busy"));
                    return;
                }
                Later(async () =>
                {
                    System.Threading.Interlocked.Decrement(ref waiting);
                    await Hear(ask);
                });
            }, () => Later(() => { Leave(); return Task.CompletedTask; }));
            Application.Run();
            host.Close();
            return shell?.Code ?? 0;
        }

        private static void Later(Func<Task> what)
        {
            try
            {
                pump.BeginInvoke(new Action(async () =>
                {
                    try { await what(); }
                    catch (Exception error) { Broke(error); }
                }));
            }
            catch (InvalidOperationException) { }  // we are closing
        }

        private static void Broke(Exception error)
        {
            Log.Say("broke", error);
            Log.Say(error.StackTrace?.Split('\n')[0].Trim() ?? "");
        }

        private static void Leave()
        {
            if (shell == null || shell.IsDisposed) Application.ExitThread();
            else shell.Close();
        }

        private static async Task Hear(Ask ask)
        {
            if (ask.Id < 0) return;
            if (ask.Do == "hello")
            {
                root = ask.Text("root");
                try { runtime = CoreWebView2Environment.GetAvailableBrowserVersionString(); }
                catch (WebView2RuntimeNotFoundException) { runtime = null; }
#if TRIAL
                if (Environment.GetEnvironmentVariable("TAKETURN_TRIAL_NO_RUNTIME") == "1") runtime = null;
#endif
                bool fits = ask.Number("version") == Channel.Version;
                host.Answer(ask, ("version", Channel.Version), ("helper", Application.ProductVersion), ("runtime", runtime), ("backend", "webview2"),
                    ("can", new List<object> { "socket", "field", "signin", "frames", "workers", "focus", "surface" }),
#if TRIAL
                    ("trial", true));
#else
                    ("trial", false));
#endif
                if (!fits) Leave();
                return;
            }
            if (ask.Do == "open")
            {
                if (shell != null || root == null) { host.Answer(ask, ("error", "order")); return; }
                if (runtime == null) { host.Answer(ask, ("error", "runtime")); return; }
                string why;
                try
                {
                    shell = new Shell(host, ask);
                    host.Answer(ask, ("surface", await shell.Open(root, ask.Text("profile"), Math.Max(0, ask.Number("patience")), runtime)));
                    return;
                }
                catch (Refusal no) { why = no.Why; }
                catch (WebView2RuntimeNotFoundException) { why = "runtime"; }
                catch (Exception error) when (Look.IsBrowsers(error) || error is UnauthorizedAccessException || error is System.IO.IOException)
                {
                    Broke(error);
                    why = "start";
                }
                host.Answer(ask, ("error", why));
                if (shell == null) Application.ExitThread();
                else { shell.Hide(); shell.Finish(); }
                return;
            }
            if (shell == null || shell.IsDisposed) { host.Answer(ask, ("error", "order")); return; }
            await shell.Do(ask);
        }

        [DllImport("shell32.dll", CharSet = CharSet.Unicode, PreserveSig = true)]
        private static extern int SetCurrentProcessExplicitAppUserModelID(string id);
    }

    /// <summary>Ties the browser to this process: when we are gone, in whatever way, Windows ends all of it. So nothing stays behind.</summary>
    internal static class Together
    {
        private const int Extended = 9;
        private const uint KillOnClose = 0x2000;

        [StructLayout(LayoutKind.Sequential)]
        private struct Basic
        {
            public long ProcessTime, JobTime;
            public uint Flags;
            public UIntPtr Least, Most;
            public uint Active;
            public UIntPtr Affinity;
            public uint Priority, Scheduling;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct Limits
        {
            public Basic Basic;
            public ulong ReadCount, WriteCount, OtherCount, ReadBytes, WriteBytes, OtherBytes;
            public UIntPtr ProcessMemory, JobMemory, PeakProcess, PeakJob;
        }

        public static void Begin()
        {
            IntPtr job = CreateJobObject(IntPtr.Zero, null);  // never closed: Windows does that at our end
            var limits = new Limits { Basic = new Basic { Flags = KillOnClose } };
            if (job == IntPtr.Zero || !SetInformationJobObject(job, Extended, ref limits, Marshal.SizeOf<Limits>()) || !AssignProcessToJobObject(job, GetCurrentProcess()))
                Log.Say("no job: " + Marshal.GetLastWin32Error());
        }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern IntPtr CreateJobObject(IntPtr security, string name);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool SetInformationJobObject(IntPtr job, int kind, ref Limits limits, int size);
        [DllImport("kernel32.dll", SetLastError = true)]
        private static extern bool AssignProcessToJobObject(IntPtr job, IntPtr process);
        [DllImport("kernel32.dll")]
        private static extern IntPtr GetCurrentProcess();
    }
}
