using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Threading;

namespace TakeTurn.Window
{
    /// <summary>One message from the host. Its deadline counts from the moment it arrived.</summary>
    internal sealed class Ask
    {
        public Dictionary<string, object> Said;
        private readonly Stopwatch since = Stopwatch.StartNew();

        public int Id => Number("id");
        public string Do => Text("do");
        public string Text(string name) => Said.TryGetValue(name, out object value) ? value as string : null;
        public bool Yes(string name) => Said.TryGetValue(name, out object value) && value is true;
        public int Number(string name) => Said.TryGetValue(name, out object value) && value is double number
            && Math.Floor(number) == number && Math.Abs(number) <= int.MaxValue ? (int)number : -1;
        public bool Late => Number("within") is int within && within >= 0 && since.Elapsed.TotalMilliseconds >= within;
    }

    /// <summary>The two pipes that only the host holds: four bytes with the length, lowest first, and then one JSON object in UTF-8.
    /// When the host is gone the pipe ends, and so do we.</summary>
    internal sealed class Channel
    {
        public const int Version = 1;
        private const int Most = 8 * 1024 * 1024;  // bytes, one message. A line of 1 MB may double when it is quoted
        private const int Waiting = 1000;  // messages that the host has not read. More than that, and it hangs

        private static readonly UTF8Encoding Utf8 = new UTF8Encoding(false, true);
        private readonly Stream from = Console.OpenStandardInput(), to = Console.OpenStandardOutput();
        private readonly BlockingCollection<byte[]> out_ = new BlockingCollection<byte[]>(Waiting);
        private readonly Thread writer;

        public Channel()
        {
            writer = new Thread(Write) { IsBackground = true, Name = "to the host" };
            writer.Start();
        }

        /// <summary>Read until the host is gone or says something that is no message. Runs on a thread of its own.</summary>
        public void Listen(Action<Ask> heard, Action gone)
        {
            new Thread(() =>
            {
                try
                {
                    var size = new byte[4];
                    while (Fill(size, 4))
                    {
                        uint length = BitConverter.ToUInt32(size, 0);
                        if (length == 0 || length > Most) break;
                        var data = new byte[length];
                        if (!Fill(data, (int)length)) break;
                        heard(new Ask { Said = Json.Object(Utf8.GetString(data)) });
                    }
                }
                catch (Exception error) when (error is IOException || error is FormatException || error is ArgumentException || error is ObjectDisposedException)
                {
                    Log.Say("the host's channel: " + error.GetType().Name);
                }
                gone();
            })
            { IsBackground = true, Name = "from the host" }.Start();
        }

        private bool Fill(byte[] data, int length)
        {
            int have = 0;
            while (have < length)
            {
                int read = from.Read(data, have, length - have);
                if (read <= 0) return false;
                have += read;
            }
            return true;
        }

        public void Say(Dictionary<string, object> what)
        {
            byte[] data = Utf8.GetBytes(Json.Write(what));
            if (data.Length > Most) { Log.Say("a message too long for the host"); return; }
            try
            {
                if (!out_.TryAdd(data)) Log.Say("the host reads nothing, so I dropped a message");
            }
            catch (InvalidOperationException) { }  // we are closing
        }

        public void Answer(Ask ask, params (string, object)[] what)
        {
            var said = new Dictionary<string, object> { ["id"] = ask.Id };
            foreach (var (name, value) in what) said[name] = value;
            Say(said);
        }

        public void Tell(string happened, params (string, object)[] what)
        {
            var said = new Dictionary<string, object> { ["event"] = happened };
            foreach (var (name, value) in what) said[name] = value;
            Say(said);
        }

        private void Write()
        {
            try
            {
                foreach (byte[] data in out_.GetConsumingEnumerable())
                {
                    to.Write(BitConverter.GetBytes((uint)data.Length), 0, 4);
                    to.Write(data, 0, data.Length);
                    to.Flush();
                }
            }
            catch (IOException) { }  // the host is gone, and the reader says so
        }

        /// <summary>Say the rest, for a moment at most.</summary>
        public void Close()
        {
            out_.CompleteAdding();
            writer.Join(500);
        }
    }

    /// <summary>What went wrong, for a person who looks into the host's folder. Never an address, a title or a line of a page.</summary>
    internal static class Log
    {
        public static void Say(string words)
        {
            try { Console.Error.WriteLine(DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss ") + words); }
            catch (IOException) { }
        }

        public static void Say(string where, Exception error) => Say($"{where}: {error.GetType().Name} {error.HResult:X8}");
    }
}
