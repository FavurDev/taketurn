using System;
using System.Globalization;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;

namespace TakeTurn.Window
{
    /// <summary>Which addresses this window opens, and how it names them.</summary>
    internal static class Address
    {
        // A page for signing in on the game's own site. Its path is all that we may look at, and the host then keeps out of it
        private static readonly Regex SignIn = new Regex(
            @"(^|/)(log-?in|log-?on|sign-?in|sign-?up|sign-?on|register|oauth2?|openid|saml2?|sso|auth|authorize|authenticate|consent|mfa|2fa|password|reset-password|account/login)([/.]|$)",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

        /// <summary>Scheme, name and port, in one form for all ways to write them. Empty for an address that we do not open.</summary>
        public static string Origin(string address)
        {
            if (!Uri.TryCreate(address, UriKind.Absolute, out Uri at) || at.Scheme != "https" && at.Scheme != "http" || at.Host == "") return "";
            string host = at.HostNameType == UriHostNameType.IPv6 ? at.Host : at.IdnHost;
            return $"{at.Scheme}://{host.ToLowerInvariant()}{(at.IsDefaultPort ? "" : ":" + at.Port.ToString(CultureInfo.InvariantCulture))}";
        }

        /// <summary>A game that is being made, on this very computer.</summary>
        public static bool Local(string origin) => Regex.IsMatch(origin, @"^http://(localhost|127\.0\.0\.1)(:\d+)?$");

        /// <summary>May this window go there? home: the origin that the host opened. A site may send a player to another one to sign in.</summary>
        public static bool May(string address, string home)
        {
            if (address == "about:blank") return true;
            string origin = Origin(address);
            if (origin == "" || new Uri(address).UserInfo != "") return false;
            return origin.StartsWith("https://", StringComparison.Ordinal) || Local(home) && Local(origin);
        }

        /// <summary>The page looks like one for signing in, and it is not the page that was opened.</summary>
        public static bool SignsIn(string address, string opened)
        {
            if (!Uri.TryCreate(address, UriKind.Absolute, out Uri at) || !Uri.TryCreate(opened, UriKind.Absolute, out Uri was)) return false;
            return at.AbsolutePath != was.AbsolutePath && SignIn.IsMatch(at.AbsolutePath);
        }

        /// <summary>A page's title, safe to stand in ours. Empty when it holds a part of the address, such as a token.</summary>
        public static string Title(string title, string address)
        {
            var plain = new StringBuilder();
            foreach (char one in title ?? "")
            {
                var kind = char.GetUnicodeCategory(one);  // no line breaks, and nothing that turns the text around
                if (kind == UnicodeCategory.Control || kind == UnicodeCategory.Format || kind == UnicodeCategory.LineSeparator || kind == UnicodeCategory.ParagraphSeparator) plain.Append(' ');
                else plain.Append(one);
            }
            string said = Regex.Replace(plain.ToString(), @"\s+", " ").Trim();
            if (Regex.IsMatch(said, @"\w+://|\?\S*=")) return "";
            if (Uri.TryCreate(address, UriKind.Absolute, out Uri at))
            {
                if (at.Host != "" && said.IndexOf(at.Host + "/", StringComparison.OrdinalIgnoreCase) >= 0) return "";
                string[] secrets = (at.Query.TrimStart('?') + "&" + at.Fragment.TrimStart('#')).Split('&', '=', '/', '?');
                foreach (string one in secrets.SelectMany(one => new[] { one, Unescape(one) }))
                    if (one.Length >= 6 && said.IndexOf(one, StringComparison.OrdinalIgnoreCase) >= 0) return "";
            }
            if (said.Length <= 60) return said;
            int cut = char.IsHighSurrogate(said[56]) ? 56 : 57;
            return said.Substring(0, cut) + "...";
        }

        private static string Unescape(string text)
        {
            try { return Uri.UnescapeDataString(text.Replace('+', ' ')); }
            catch (UriFormatException) { return text; }
        }
    }
}
