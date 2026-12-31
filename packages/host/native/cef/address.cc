#include "address.h"

#include <algorithm>
#include <regex>

#include "include/cef_parser.h"

namespace address {
namespace {
std::string Low(std::string text) {
  std::transform(text.begin(), text.end(), text.begin(), [](unsigned char one) { return one < 128 ? std::tolower(one) : one; });
  return text;
}

struct Parts {
  std::string origin, path, query, host;
  bool named = false;  // there is a name or a password in it
};

bool Parse(const std::string& address, Parts& to) {
  CefURLParts parts;
  if (!CefParseURL(address, parts)) return false;
  std::string scheme = CefString(&parts.scheme), port = CefString(&parts.port);
  to.host = CefString(&parts.host);
  to.path = CefString(&parts.path);
  to.query = CefString(&parts.query).ToString() + "&" + CefString(&parts.fragment).ToString();
  to.named = parts.username.length || parts.password.length;
  if ((scheme == "https" || scheme == "http") && !to.host.empty())
    to.origin = scheme + "://" + to.host + (port.empty() || port == (scheme == "https" ? "443" : "80") ? "" : ":" + port);
  return true;
}

// A game that is being made, on this very computer
bool Local(const std::string& origin) {
  static const std::regex local(R"(^http://(localhost|127\.0\.0\.1)(:\d+)?$)");
  return std::regex_match(origin, local);
}
}  // namespace

std::string Origin(const std::string& address) {
  Parts parts;
  return Parse(address, parts) ? parts.origin : "";
}

bool May(const std::string& address, const std::string& home) {
  if (address == "about:blank") return true;
  Parts parts;
  if (!Parse(address, parts) || parts.origin.empty() || parts.named) return false;
  return parts.origin.starts_with("https://") || Local(home) && Local(parts.origin);
}

// Its path is all that we may look at, and the host then keeps out of it
bool SignsIn(const std::string& address, const std::string& opened) {
  static const std::regex sign_in(
      R"((^|/)(log-?in|log-?on|sign-?in|sign-?up|sign-?on|register|oauth2?|openid|saml2?|sso|auth|authorize|authenticate|consent|mfa|2fa|password|reset-password|account/login)([/.]|$))",
      std::regex::icase);
  Parts at, was;
  return Parse(address, at) && Parse(opened, was) && at.path != was.path && std::regex_search(at.path.substr(0, 2000), sign_in);
}

std::string Title(const std::string& title, const std::string& address) {
  std::u16string plain;
  for (char16_t one : CefString(title).ToString16()) {
    // No line breaks, and nothing that turns the text around
    bool odd = one < 0x20 || one >= 0x7f && one < 0xa0 || one == 0xad || one >= 0x600 && one <= 0x605 || one == 0x61c || one == 0x6dd || one == 0x70f || one == 0x180e
        || one >= 0x200b && one <= 0x200f || one >= 0x2028 && one <= 0x202e || one >= 0x2060 && one <= 0x206f || one == 0xfeff || one >= 0xfff9 && one <= 0xfffb;
    if (odd || one == u' ' || one == 0xa0) {
      if (!plain.empty() && plain.back() != u' ') plain += u' ';
    } else {
      plain += one;
    }
  }
  if (plain.size() > 500) plain.resize(500);  // nobody reads more, and a page may make it as long as it likes
  if (!plain.empty() && plain.back() == u' ') plain.pop_back();
  std::string said = CefString(plain).ToString(), low = Low(said);
  static const std::regex odd(R"(\w://|\?\S*=)");
  if (std::regex_search(said, odd)) return "";
  Parts at;
  if (Parse(address, at)) {
    if (!at.host.empty() && low.find(at.host + "/") != std::string::npos) return "";
    std::string part;
    for (char one : at.query + "&") {
      if (std::string("&=/?").find(one) == std::string::npos) {
        part += one;
        continue;
      }
      auto rule = static_cast<cef_uri_unescape_rule_t>(UU_SPACES | UU_PATH_SEPARATORS | UU_URL_SPECIAL_CHARS_EXCEPT_PATH_SEPARATORS | UU_REPLACE_PLUS_WITH_SPACE);
      for (const std::string& secret : {part, CefURIDecode(part, true, rule).ToString()})
        if (secret.size() >= 6 && low.find(Low(secret)) != std::string::npos) return "";
      part.clear();
    }
  }
  if (plain.size() <= 60) return said;
  return CefString(plain.substr(0, plain[56] >= 0xd800 && plain[56] < 0xdc00 ? 56 : 57)).ToString() + "...";
}
}  // namespace address
