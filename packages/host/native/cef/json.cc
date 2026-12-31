#include "json.h"

#include <charconv>
#include <cmath>
#include <iomanip>
#include <locale>
#include <sstream>

namespace {
constexpr int kDeep = 200;

void Quote(const std::string& text, std::string& to) {
  to += '"';
  for (char one : text) {
    if (one == '"' || one == '\\') {
      to += '\\';
      to += one;
    } else if (static_cast<unsigned char>(one) < 0x20) {
      constexpr char hex[] = "0123456789abcdef";
      to += "\\u00";
      to += hex[one >> 4];
      to += hex[one & 15];
    } else {
      to += one;
    }
  }
  to += '"';
}

void Put(const Json& what, std::string& to) {
  if (auto yes = what.As<bool>()) {
    to += *yes ? "true" : "false";
  } else if (auto number = what.As<double>()) {
    if (std::floor(*number) == *number && std::fabs(*number) < 1e15) {
      to += std::to_string(static_cast<long long>(*number));
    } else if (std::isfinite(*number)) {
      std::ostringstream text;
      text.imbue(std::locale::classic());  // a point, whatever the language of this computer is
      text << std::setprecision(17) << *number;
      to += text.str();
    } else {
      to += "null";
    }
  } else if (auto words = what.As<std::string>()) {
    Quote(*words, to);
  } else if (auto list = what.As<Json::List>()) {
    to += '[';
    for (const Json& one : *list) {
      if (&one != list->data()) to += ',';
      Put(one, to);
    }
    to += ']';
  } else if (auto map = what.As<Json::Map>()) {
    to += '{';
    for (const auto& one : *map) {
      if (&one != map->data()) to += ',';
      Quote(one.first, to);
      to += ':';
      Put(one.second, to);
    }
    to += '}';
  } else {
    to += "null";
  }
}

struct Reader {
  const char *at, *end;

  void Skip() {
    while (at < end && (*at == ' ' || *at == '\t' || *at == '\n' || *at == '\r')) at++;
  }
  bool Take(char one) {
    Skip();
    return at < end && *at == one && ++at;
  }
  bool Word(std::string_view word) {
    if (static_cast<size_t>(end - at) < word.size() || std::string_view(at, word.size()) != word) return false;
    at += word.size();
    return true;
  }
  bool Hex(unsigned& to) {
    if (end - at < 4) return false;
    auto done = std::from_chars(at, at + 4, to, 16);
    return done.ec == std::errc() && done.ptr == (at += 4);
  }
  static void Letter(unsigned one, std::string& to) {
    if (one < 0x80) {
      to += static_cast<char>(one);
    } else if (one < 0x800) {
      to += static_cast<char>(0xc0 | one >> 6);
      to += static_cast<char>(0x80 | (one & 63));
    } else if (one < 0x10000) {
      to += static_cast<char>(0xe0 | one >> 12);
      to += static_cast<char>(0x80 | (one >> 6 & 63));
      to += static_cast<char>(0x80 | (one & 63));
    } else {
      to += static_cast<char>(0xf0 | one >> 18);
      to += static_cast<char>(0x80 | (one >> 12 & 63));
      to += static_cast<char>(0x80 | (one >> 6 & 63));
      to += static_cast<char>(0x80 | (one & 63));
    }
  }
  bool Text(std::string& to) {
    if (!Take('"')) return false;
    while (at < end) {
      const char* from = at;
      while (at < end && *at != '"' && *at != '\\' && static_cast<unsigned char>(*at) >= 0x20) at++;
      to.append(from, at);
      if (at == end || static_cast<unsigned char>(*at) < 0x20) return false;
      if (*at++ == '"') return true;
      if (at == end) return false;
      constexpr std::string_view names = "\"\\/bfnrt", means = "\"\\/\b\f\n\r\t";
      char one = *at++;
      if (size_t which = names.find(one); which != names.npos) {
        to += means[which];
        continue;
      }
      unsigned letter = 0, low = 0;
      if (one != 'u' || !Hex(letter)) return false;
      if (letter >= 0xd800 && letter < 0xe000) {  // one half of a letter, and the other half has to follow
        const char* before = at;
        if (letter < 0xdc00 && Word("\\u") && Hex(low) && low >= 0xdc00 && low < 0xe000) {
          letter = 0x10000 + ((letter - 0xd800) << 10) + (low - 0xdc00);
        } else {
          at = before;
          letter = 0xfffd;
        }
      }
      Letter(letter, to);
    }
    return false;
  }
  bool Value(Json& to, int deep) {
    Skip();
    if (at == end || deep > kDeep) return false;
    if (*at == '"') return Text(to.is.emplace<std::string>());
    if (Take('[')) {
      auto& list = to.is.emplace<Json::List>();
      if (Take(']')) return true;
      do
        if (!Value(list.emplace_back(), deep + 1)) return false;
      while (Take(','));
      return Take(']');
    }
    if (Take('{')) {
      auto& map = to.is.emplace<Json::Map>();
      if (Take('}')) return true;
      do {
        auto& one = map.emplace_back();
        if (!Text(one.first) || !Take(':') || !Value(one.second, deep + 1)) return false;
      } while (Take(','));
      return Take('}');
    }
    if (Word("null")) return true;
    if (bool yes = Word("true"); yes || Word("false")) {
      to.is = yes;
      return true;
    }
    if (*at != '-' && (*at < '0' || *at > '9')) return false;
    const char* from = at;
    while (at < end && (*at >= '0' && *at <= '9' || *at == '-' || *at == '+' || *at == '.' || *at == 'e' || *at == 'E')) at++;
    std::istringstream text(std::string(from, at));
    text.imbue(std::locale::classic());
    return text >> to.is.emplace<double>() && text.peek() == std::char_traits<char>::eof();
  }
};
}  // namespace

const Json& Json::operator[](std::string_view name) const {
  static const Json nothing;
  if (auto map = As<Map>())
    for (const auto& [key, value] : *map)
      if (key == name) return value;
  return nothing;
}

void Json::Set(std::string_view name, Json value) {
  if (!As<Map>()) is = Map();
  auto& map = std::get<Map>(is);
  for (auto& one : map)
    if (one.first == name) return void(one.second = std::move(value));
  map.emplace_back(name, std::move(value));
}

std::string Json::Text() const { return As<std::string>() ? *As<std::string>() : ""; }

int Json::Number(int none) const {
  auto number = As<double>();
  return number && std::floor(*number) == *number && std::fabs(*number) <= 2147483647 ? static_cast<int>(*number) : none;
}

bool Json::Yes() const { return As<bool>() && *As<bool>(); }

const Json::List& Json::All() const {
  static const List nothing;
  return As<List>() ? *As<List>() : nothing;
}

std::string Json::Write() const {
  std::string text;
  Put(*this, text);
  return text;
}

std::optional<Json> Json::Read(std::string_view text) {
  Reader reader{text.data(), text.data() + text.size()};
  Json made;
  if (!reader.Value(made, 0)) return {};
  reader.Skip();
  if (reader.at != reader.end) return {};
  return made;
}

Json Make(Fields fields) {
  Json::Map made;
  for (const auto& [name, value] : fields) made.emplace_back(name, value);
  return made;
}
