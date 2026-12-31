// A small JSON of our own, with plain values. CEF has one too, but its values belong to each other, and one that moved can end the program.
#pragma once

#include <initializer_list>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <variant>
#include <vector>

struct Json {
  using List = std::vector<Json>;
  using Map = std::vector<std::pair<std::string, Json>>;
  std::variant<std::nullptr_t, bool, double, std::string, List, Map> is = nullptr;

  Json() = default;
  Json(std::nullptr_t) {}
  Json(bool one) : is(one) {}
  Json(int one) : is(static_cast<double>(one)) {}
  Json(const char* one) : is(std::string(one)) {}
  Json(std::string one) : is(std::move(one)) {}
  Json(List one) : is(std::move(one)) {}
  Json(Map one) : is(std::move(one)) {}

  template <class T>
  const T* As() const { return std::get_if<T>(&is); }
  const Json& operator[](std::string_view name) const;  // null when it is not there, or this is no object
  void Set(std::string_view name, Json value);

  std::string Text() const;                 // empty when it is no text
  int Number(int none = -1) const;          // of a whole one
  bool Yes() const;                         // true, and nothing else
  const List& All() const;                  // empty when it is no list

  std::string Write() const;
  static std::optional<Json> Read(std::string_view text);
};
using Fields = std::initializer_list<std::pair<const char*, Json>>;

Json Make(Fields fields);
