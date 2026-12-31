using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace TakeTurn.Window
{
    /// <summary>JSON, and no more of it than this program needs. .NET Framework brings no reader that takes a line of 1 MB well.
    /// An object is a Dictionary, a list is a List, and a number is a double.</summary>
    internal static class Json
    {
        private const int Deepest = 200;

        public static object Read(string text)
        {
            int at = 0;
            object found = Value(text, ref at, 0);
            Space(text, ref at);
            if (at != text.Length) throw new FormatException("more than one value");
            return found;
        }

        public static Dictionary<string, object> Object(string text) =>
            Read(text) as Dictionary<string, object> ?? throw new FormatException("not an object");

        private static void Space(string text, ref int at)
        {
            while (at < text.Length && (text[at] == ' ' || text[at] == '\t' || text[at] == '\n' || text[at] == '\r')) at++;
        }

        private static object Value(string text, ref int at, int deep)
        {
            if (deep > Deepest) throw new FormatException("too deep");
            Space(text, ref at);
            if (at >= text.Length) throw new FormatException("it ends too early");
            switch (text[at])
            {
                case '{':
                    var found = new Dictionary<string, object>(StringComparer.Ordinal);
                    at++;
                    Space(text, ref at);
                    if (Took(text, ref at, '}')) return found;
                    while (true)
                    {
                        Space(text, ref at);
                        string name = Text(text, ref at);
                        Space(text, ref at);
                        if (!Took(text, ref at, ':')) throw new FormatException("no colon");
                        found[name] = Value(text, ref at, deep + 1);
                        Space(text, ref at);
                        if (Took(text, ref at, '}')) return found;
                        if (!Took(text, ref at, ',')) throw new FormatException("no comma");
                    }
                case '[':
                    var all = new List<object>();
                    at++;
                    Space(text, ref at);
                    if (Took(text, ref at, ']')) return all;
                    while (true)
                    {
                        all.Add(Value(text, ref at, deep + 1));
                        Space(text, ref at);
                        if (Took(text, ref at, ']')) return all;
                        if (!Took(text, ref at, ',')) throw new FormatException("no comma");
                    }
                case '"': return Text(text, ref at);
                case 't': return Word(text, ref at, "true", true);
                case 'f': return Word(text, ref at, "false", false);
                case 'n': return Word(text, ref at, "null", null);
                default:
                    int from = at;
                    while (at < text.Length && "+-0123456789.eE".IndexOf(text[at]) >= 0) at++;
                    if (from == at || !double.TryParse(text.Substring(from, at - from), NumberStyles.Float, CultureInfo.InvariantCulture, out double number))
                        throw new FormatException("not a value");
                    return number;
            }
        }

        private static bool Took(string text, ref int at, char one)
        {
            if (at >= text.Length || text[at] != one) return false;
            at++;
            return true;
        }

        private static object Word(string text, ref int at, string word, object means)
        {
            if (string.CompareOrdinal(text, at, word, 0, word.Length) != 0) throw new FormatException("not a value");
            at += word.Length;
            return means;
        }

        private static string Text(string text, ref int at)
        {
            if (!Took(text, ref at, '"')) throw new FormatException("no text");
            int from = at;
            while (at < text.Length && text[at] != '"' && text[at] != '\\')
                if (text[at++] < ' ') throw new FormatException("a raw control character");
            if (at < text.Length && text[at] == '"') return text.Substring(from, at++ - from);
            var made = new StringBuilder(text, from, at - from, Math.Max(16, at - from + 64));
            while (true)
            {
                if (at >= text.Length) throw new FormatException("a text without an end");
                char one = text[at++];
                if (one == '"') return made.ToString();
                if (one < ' ') throw new FormatException("a raw control character");
                if (one != '\\') { made.Append(one); continue; }
                if (at >= text.Length) throw new FormatException("a text without an end");
                one = text[at++];
                if (one == 'u')
                {
                    if (at + 4 > text.Length || !ushort.TryParse(text.Substring(at, 4), NumberStyles.AllowHexSpecifier, CultureInfo.InvariantCulture, out ushort code))
                        throw new FormatException("a wrong escape");
                    made.Append((char)code);
                    at += 4;
                    continue;
                }
                int which = "\"\\/bfnrt".IndexOf(one);
                if (which < 0) throw new FormatException("a wrong escape");
                made.Append("\"\\/\b\f\n\r\t"[which]);
            }
        }

        public static string Write(object value)
        {
            var made = new StringBuilder();
            Write(made, value);
            return made.ToString();
        }

        private static void Write(StringBuilder made, object value)
        {
            switch (value)
            {
                case null: made.Append("null"); break;
                case bool yes: made.Append(yes ? "true" : "false"); break;
                case string text: Quote(made, text); break;
                case int or long or uint: made.Append(Convert.ToString(value, CultureInfo.InvariantCulture)); break;
                case double number:
                    if (double.IsNaN(number) || double.IsInfinity(number)) throw new FormatException("not a number");
                    made.Append(Math.Floor(number) == number && Math.Abs(number) < 1e15 ? ((long)number).ToString(CultureInfo.InvariantCulture)
                        : number.ToString("R", CultureInfo.InvariantCulture));
                    break;
                case IDictionary<string, object> found:
                    made.Append('{');
                    bool first = true;
                    foreach (var one in found)
                    {
                        if (!first) made.Append(',');
                        first = false;
                        Quote(made, one.Key);
                        made.Append(':');
                        Write(made, one.Value);
                    }
                    made.Append('}');
                    break;
                case System.Collections.IEnumerable all:
                    made.Append('[');
                    bool begun = false;
                    foreach (object one in all)
                    {
                        if (begun) made.Append(',');
                        begun = true;
                        Write(made, one);
                    }
                    made.Append(']');
                    break;
                default: throw new FormatException("I cannot write " + value.GetType().Name);
            }
        }

        private static void Quote(StringBuilder made, string text)
        {
            made.Append('"');
            int kept = 0;
            for (int at = 0; at < text.Length; at++)
            {
                char one = text[at];
                bool pair = char.IsHighSurrogate(one) && at + 1 < text.Length && char.IsLowSurrogate(text[at + 1]);
                if (pair) { at++; continue; }
                if (one >= ' ' && one != '"' && one != '\\' && !char.IsSurrogate(one)) continue;
                made.Append(text, kept, at - kept);
                kept = at + 1;
                if (one == '"' || one == '\\') made.Append('\\').Append(one);
                else if (one == '\n') made.Append("\\n");
                else made.Append("\\u").Append(((int)one).ToString("x4", CultureInfo.InvariantCulture));  // half a character too: UTF-8 has none
            }
            made.Append(text, kept, text.Length - kept).Append('"');
        }
    }
}
