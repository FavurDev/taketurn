using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;

namespace TakeTurn.Window
{
    /// <summary>Why the window did not open: a word that the host knows. It has the words for a person.</summary>
    internal sealed class Refusal : Exception
    {
        public readonly string Why;
        public Refusal(string why) : base(why) { Why = why; }
    }

    /// <summary>The saved browser of one site: browsers/w1-(hash of its origin), in the host's own folder. The name is short, because a
    /// browser puts up to 149 more letters behind it, and Windows takes 259 in all. Past that it drops what a site keeps, and says nothing.
    /// One window has it at a time, from before the browser starts until all of the browser is gone.</summary>
    internal sealed class Profile : IDisposable
    {
        private const string Format = "taketurn-profile/1";
        private const string Backend = "webview2";
        private const int Longest = 110;

        public readonly string Folder;  // the browser's own files
        private readonly string home, origin;
        private FileStream lease;

        private Profile(string home, string origin)
        {
            this.home = home;
            this.origin = origin;
            Folder = Path.Combine(home, "d");
        }

        /// <summary>The folder's name for an origin. The host makes the same one, and we compare.</summary>
        public static string Name(string origin)
        {
            using (var sha = SHA256.Create())
            {
                var hash = new StringBuilder();
                foreach (byte one in sha.ComputeHash(Encoding.UTF8.GetBytes(Format + "\n" + Backend + "\n" + origin))) hash.Append(one.ToString("x2"));
                return "w1-" + hash.ToString(0, 20);  // of our first format for WebView2. Two sites with one name would not mix: see Bind
            }
        }

        /// <summary>Take the profile, or say why not: "busy", "folder", "long", "profile" or "older".</summary>
        public static async Task<Profile> Take(string root, string name, string origin, int patience)
        {
            if (name != Name(origin) || !Path.IsPathRooted(root)) throw new Refusal("profile");
            var made = new Profile(Path.Combine(root, "browsers", name), origin);
            if (made.Folder.Length > Longest) throw new Refusal("long");
            try
            {
                Directory.CreateDirectory(made.home);
                foreach (string one in new[] { Path.Combine(root, "browsers"), made.home, made.Folder })
                    if (Directory.Exists(one) && (File.GetAttributes(one) & FileAttributes.ReparsePoint) != 0) throw new Refusal("profile");  // it leads elsewhere
                var waited = Stopwatch.StartNew();
                while (true)
                {
                    try
                    {
                        made.lease = new FileStream(Path.Combine(made.home, "lease"), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);
                        break;
                    }
                    catch (IOException error) when ((error.HResult & 0xFFFF) == 32 || (error.HResult & 0xFFFF) == 33)  // somebody has it open
                    {
                        if (waited.ElapsedMilliseconds > patience) throw new Refusal("busy");
                    }
                    await Task.Delay(50);
                }
                made.Bind();
                return made;
            }
            catch (Exception error) when (error is IOException || error is UnauthorizedAccessException)
            {
                Log.Say("the saved browser", error);
                made.Dispose();
                throw new Refusal("folder");
            }
            catch (Refusal)
            {
                made.Dispose();
                throw;
            }
        }

        private string Note => Path.Combine(home, "profile.json");

        /// <summary>The folder says whose it is. One that says something else is never opened and never written over.</summary>
        private void Bind()
        {
            if (File.Exists(Note))
            {
                Dictionary<string, object> says;
                try { says = Json.Object(File.ReadAllText(Note)); }
                catch (FormatException) { throw new Refusal("profile"); }
                if (!Says(says, "format", Format) || !Says(says, "backend", Backend) || !Says(says, "origin", origin)) throw new Refusal("profile");
                return;
            }
            if (Directory.Exists(Folder)) throw new Refusal("profile");  // a browser's files, and nothing says whose
            File.WriteAllText(Note, Json.Write(new Dictionary<string, object> { ["format"] = Format, ["backend"] = Backend, ["origin"] = origin }));
        }

        private static bool Says(Dictionary<string, object> all, string name, string value) => all.TryGetValue(name, out object is_) && is_ as string == value;

        /// <summary>A browser may refuse, or damage, files that a newer one wrote. So a much older one does not get them.</summary>
        public void Fits(string runtime)
        {
            string last = Path.Combine(home, "runtime");
            try
            {
                if (File.Exists(last) && Major(File.ReadAllText(last)) > Major(runtime)) throw new Refusal("older");
                File.WriteAllText(last, runtime);
            }
            catch (Exception error) when (error is IOException || error is UnauthorizedAccessException)
            {
                Log.Say("the saved browser", error);
                throw new Refusal("folder");
            }
        }

        private static int Major(string version) => int.TryParse(version.Trim().Split('.')[0], out int major) ? major : 0;

        public void Dispose()
        {
            lease?.Dispose();
            lease = null;
        }
    }
}
