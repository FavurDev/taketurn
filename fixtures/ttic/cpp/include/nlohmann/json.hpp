// Minimal JSON value model covering only what the fixture needs.
// API subset: parse(string)->json, dump(), object()/array(), contains(),
// is_string/is_number/is_object/is_array/is_null/is_bool, operator[](key/idx),
// get<T>(), value(key,def), push_back, size(). Correct escaping in dump.
#pragma once

#include <cctype>
#include <cstdint>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace nlohmann {

class json {
  public:
    enum class Type { Null, Bool, Int, Double, String, Array, Object };

    json() : type_(Type::Null) {}
    json(std::nullptr_t) : type_(Type::Null) {}
    json(bool b) : type_(Type::Bool), b_(b) {}
    json(int v) : type_(Type::Int), i_(v) {}
    json(long long v) : type_(Type::Int), i_(v) {}
    json(double v) : type_(Type::Double), d_(v) {}
    json(const char* s) : type_(Type::String), s_(s ? s : "") {}
    json(const std::string& s) : type_(Type::String), s_(s) {}
    json(std::string&& s) : type_(Type::String), s_(std::move(s)) {}
    json(const std::vector<json>& a) : type_(Type::Array), a_(std::make_shared<std::vector<json>>(a)) {}
    json(std::vector<json>&& a) : type_(Type::Array), a_(std::make_shared<std::vector<json>>(std::move(a))) {}
    json(const std::map<std::string, json>& o)
        : type_(Type::Object), o_(std::make_shared<std::map<std::string, json>>(o)) {}

    static json object() {
        json j;
        j.type_ = Type::Object;
        j.o_ = std::make_shared<std::map<std::string, json>>();
        return j;
    }
    static json array() {
        json j;
        j.type_ = Type::Array;
        j.a_ = std::make_shared<std::vector<json>>();
        return j;
    }

    bool is_null() const { return type_ == Type::Null; }
    bool is_bool() const { return type_ == Type::Bool; }
    bool is_number() const { return type_ == Type::Int || type_ == Type::Double; }
    bool is_int() const { return type_ == Type::Int; }
    bool is_string() const { return type_ == Type::String; }
    bool is_array() const { return type_ == Type::Array; }
    bool is_object() const { return type_ == Type::Object; }

    bool contains(const std::string& k) const {
        return type_ == Type::Object && o_ && o_->count(k) > 0;
    }
    size_t size() const {
        if (type_ == Type::Array && a_) return a_->size();
        if (type_ == Type::Object && o_) return o_->size();
        if (type_ == Type::String) return s_.size();
        return 0;
    }

    json& operator[](const std::string& k) {
        if (type_ == Type::Null) {
            type_ = Type::Object;
            o_ = std::make_shared<std::map<std::string, json>>();
        }
        if (type_ != Type::Object) throw std::runtime_error("not an object");
        if (!o_) o_ = std::make_shared<std::map<std::string, json>>();
        return (*o_)[k];
    }
    const json& operator[](const std::string& k) const {
        static json kNull;
        if (type_ != Type::Object || !o_) return kNull;
        auto it = o_->find(k);
        if (it == o_->end()) return kNull;
        return it->second;
    }
    json& operator[](size_t i) {
        if (type_ != Type::Array || !a_) throw std::runtime_error("not an array");
        return (*a_)[i];
    }
    const json& operator[](size_t i) const {
        static json kNull;
        if (type_ != Type::Array || !a_ || i >= a_->size()) return kNull;
        return (*a_)[i];
    }

    void push_back(const json& v) {
        if (type_ != Type::Array) throw std::runtime_error("not an array");
        if (!a_) a_ = std::make_shared<std::vector<json>>();
        a_->push_back(v);
    }

    std::string get_string() const {
        if (type_ == Type::String) return s_;
        if (type_ == Type::Int) return std::to_string(i_);
        if (type_ == Type::Double) return num_str(d_);
        if (type_ == Type::Bool) return b_ ? "true" : "false";
        return "";
    }
    long long get_int() const {
        if (type_ == Type::Int) return i_;
        if (type_ == Type::Double) return (long long)d_;
        if (type_ == Type::Bool) return b_ ? 1 : 0;
        if (type_ == Type::String) {
            try {
                return std::stoll(s_);
            } catch (...) {
                return 0;
            }
        }
        return 0;
    }
    double get_double() const {
        if (type_ == Type::Double) return d_;
        if (type_ == Type::Int) return (double)i_;
        if (type_ == Type::String) {
            try {
                return std::stod(s_);
            } catch (...) {
                return 0.0;
            }
        }
        return 0.0;
    }
    bool get_bool() const {
        if (type_ == Type::Bool) return b_;
        return false;
    }

    std::string value_str(const std::string& k, const std::string& def) const {
        if (!contains(k)) return def;
        const json& v = (*this)[k];
        if (v.is_string()) return v.s_;
        if (v.is_null()) return def;
        return v.get_string();
    }

    std::string dump() const {
        switch (type_) {
            case Type::Null: return "null";
            case Type::Bool: return b_ ? "true" : "false";
            case Type::Int: return std::to_string(i_);
            case Type::Double: return num_str(d_);
            case Type::String: return quote(s_);
            case Type::Array: {
                std::string o = "[";
                if (a_) {
                    for (size_t i = 0; i < a_->size(); ++i) {
                        if (i) o += ",";
                        o += (*a_)[i].dump();
                    }
                }
                return o + "]";
            }
            case Type::Object: {
                std::string o = "{";
                bool first = true;
                if (o_) {
                    for (const auto& kv : *o_) {
                        if (!first) o += ",";
                        first = false;
                        o += quote(kv.first) + ":" + kv.second.dump();
                    }
                }
                return o + "}";
            }
        }
        return "null";
    }

    static json parse(const std::string& text) {
        Parser p(text);
        json v = p.parse_value();
        p.skip_ws();
        if (!p.eof()) throw std::runtime_error("trailing chars");
        return v;
    }

  private:
    Type type_;
    bool b_ = false;
    long long i_ = 0;
    double d_ = 0.0;
    std::string s_;
    std::shared_ptr<std::vector<json>> a_;
    std::shared_ptr<std::map<std::string, json>> o_;

    static std::string num_str(double v) {
        char buf[32];
        std::snprintf(buf, sizeof(buf), "%.17g", v);
        return std::string(buf);
    }
    static std::string quote(const std::string& s) {
        std::string o = "\"";
        char hb[] = "0123456789abcdef";
        for (unsigned char c : s) {
            switch (c) {
                case '"': o += "\\\""; break;
                case '\\': o += "\\\\"; break;
                case '\n': o += "\\n"; break;
                case '\r': o += "\\r"; break;
                case '\t': o += "\\t"; break;
                case '\b': o += "\\b"; break;
                case '\f': o += "\\f"; break;
                default:
                    if (c < 0x20) {
                        o += "\\u00";
                        o += hb[(c >> 4) & 0xF];
                        o += hb[c & 0xF];
                    } else {
                        o += (char)c;
                    }
            }
        }
        return o + "\"";
    }

    struct Parser {
        const std::string& t;
        size_t i = 0;
        explicit Parser(const std::string& s) : t(s) {}
        bool eof() const { return i >= t.size(); }
        void skip_ws() {
            while (i < t.size() && (t[i] == ' ' || t[i] == '\t' || t[i] == '\n' || t[i] == '\r')) ++i;
        }
        char peek() const { return i < t.size() ? t[i] : '\0'; }
        char get() {
            if (i >= t.size()) throw std::runtime_error("eof");
            return t[i++];
        }
        void expect(char c) {
            skip_ws();
            if (get() != c) throw std::runtime_error("syntax");
        }
        json parse_value() {
            skip_ws();
            char c = peek();
            if (c == '{') return parse_obj();
            if (c == '[') return parse_arr();
            if (c == '"') return json(parse_str());
            if (c == 't') return parse_lit("true", json(true));
            if (c == 'f') return parse_lit("false", json(false));
            if (c == 'n') return parse_lit("null", json());
            return parse_num();
        }
        json parse_lit(const std::string& lit, const json& v) {
            if (t.compare(i, lit.size(), lit) != 0) throw std::runtime_error("literal");
            i += lit.size();
            return v;
        }
        json parse_obj() {
            expect('{');
            json o = json::object();
            skip_ws();
            if (peek() == '}') {
                get();
                return o;
            }
            while (true) {
                skip_ws();
                if (peek() != '"') throw std::runtime_error("key");
                std::string k = parse_str();
                expect(':');
                o[k] = parse_value();
                skip_ws();
                char c = get();
                if (c == '}') break;
                if (c != ',') throw std::runtime_error("comma");
            }
            return o;
        }
        json parse_arr() {
            expect('[');
            json a = json::array();
            skip_ws();
            if (peek() == ']') {
                get();
                return a;
            }
            while (true) {
                a.push_back(parse_value());
                skip_ws();
                char c = get();
                if (c == ']') break;
                if (c != ',') throw std::runtime_error("comma");
            }
            return a;
        }
        std::string parse_str() {
            expect('"');
            std::string o;
            while (true) {
                if (i >= t.size()) throw std::runtime_error("str eof");
                char c = t[i++];
                if (c == '"') break;
                if (c == '\\') {
                    if (i >= t.size()) throw std::runtime_error("esc eof");
                    char e = t[i++];
                    switch (e) {
                        case '"': o += '"'; break;
                        case '\\': o += '\\'; break;
                        case '/': o += '/'; break;
                        case 'n': o += '\n'; break;
                        case 'r': o += '\r'; break;
                        case 't': o += '\t'; break;
                        case 'b': o += '\b'; break;
                        case 'f': o += '\f'; break;
                        case 'u': {
                            if (i + 4 > t.size()) throw std::runtime_error("u eof");
                            unsigned cp = 0;
                            for (int k = 0; k < 4; ++k) {
                                char h = t[i++];
                                cp <<= 4;
                                if (h >= '0' && h <= '9') cp |= (unsigned)(h - '0');
                                else if (h >= 'a' && h <= 'f') cp |= (unsigned)(h - 'a' + 10);
                                else if (h >= 'A' && h <= 'F') cp |= (unsigned)(h - 'A' + 10);
                                else throw std::runtime_error("hex");
                            }
                            // Encode UTF-8 (handle surrogate pairs).
                            if (cp >= 0xD800 && cp <= 0xDBFF && i + 6 <= t.size() && t[i] == '\\' &&
                                t[i + 1] == 'u') {
                                i += 2;
                                unsigned lo = 0;
                                for (int k = 0; k < 4; ++k) {
                                    char h = t[i++];
                                    lo <<= 4;
                                    if (h >= '0' && h <= '9') lo |= (unsigned)(h - '0');
                                    else if (h >= 'a' && h <= 'f') lo |= (unsigned)(h - 'a' + 10);
                                    else if (h >= 'A' && h <= 'F') lo |= (unsigned)(h - 'A' + 10);
                                    else throw std::runtime_error("hex");
                                }
                                cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
                            }
                            if (cp < 0x80) {
                                o += (char)cp;
                            } else if (cp < 0x800) {
                                o += (char)(0xC0 | (cp >> 6));
                                o += (char)(0x80 | (cp & 0x3F));
                            } else if (cp < 0x10000) {
                                o += (char)(0xE0 | (cp >> 12));
                                o += (char)(0x80 | ((cp >> 6) & 0x3F));
                                o += (char)(0x80 | (cp & 0x3F));
                            } else {
                                o += (char)(0xF0 | (cp >> 18));
                                o += (char)(0x80 | ((cp >> 12) & 0x3F));
                                o += (char)(0x80 | ((cp >> 6) & 0x3F));
                                o += (char)(0x80 | (cp & 0x3F));
                            }
                            break;
                        }
                        default: throw std::runtime_error("escape");
                    }
                } else {
                    o += c;
                }
            }
            return o;
        }
        json parse_num() {
            skip_ws();
            size_t s = i;
            if (peek() == '-') get();
            while (std::isdigit((unsigned char)peek())) get();
            bool dbl = false;
            if (peek() == '.') {
                dbl = true;
                get();
                while (std::isdigit((unsigned char)peek())) get();
            }
            if (peek() == 'e' || peek() == 'E') {
                dbl = true;
                get();
                if (peek() == '+' || peek() == '-') get();
                while (std::isdigit((unsigned char)peek())) get();
            }
            std::string tok = t.substr(s, i - s);
            if (tok.empty() || tok == "-") throw std::runtime_error("number");
            try {
                if (dbl) return json(std::stod(tok));
                return json((long long)std::stoll(tok));
            } catch (...) {
                throw std::runtime_error("number");
            }
        }
    };
};

}  // namespace nlohmann
