// TakeTurn endpoint 1.0.0 for C++17. MIT license. Does nothing unless the game is started with ?taketurn=1.
//
// Lets TakeTurn (https://github.com/FavurDev/taketurn) read your running game and act in it. It needs no library.
// Make a file taketurn.cpp that holds only these two lines, so that windows.h stays out of your game:
//     #define TAKETURN_IMPLEMENTATION
//     #include "taketurn.hpp"
// Then, in a raylib game:
//     taketurn::Endpoint agent;
//     agent.name = "Hop";
//     agent.set_title = [](const std::string& title) { SetWindowTitle(title.c_str()); };
//     agent.state = [&] { return taketurn::Json{{"player", player}, {"score", score}, {"over", over}}; };
//     agent.stick("move", "Walk. Holds until changed. 0 stops");
//     agent.button("jump", "Jump, from the ground");
//     agent.tool("reset", "Start again", {{"seed", 1}}, [&](const taketurn::Json& args) {
//         new_game(args["seed"].number<int>());
//         return nullptr;  // or {{"error", "why it could not"}}
//     });
//     agent.start(argc, argv);
//     while (!WindowShouldClose()) {
//         agent.frame();  // before your own input
//         float walk = IsKeyDown(KEY_RIGHT) - IsKeyDown(KEY_LEFT) + agent.axis("x");
//         bool jump = IsKeyPressed(KEY_SPACE) || agent.pressed("jump");
// With SDL, SDL_SetWindowTitle(window, title.c_str()) and SDL_GetKeyboardState(nullptr)[SDL_SCANCODE_SPACE] take the place
// of raylib's calls, and with SFML window.setTitle(title) and sf::Keyboard::isKeyPressed(sf::Keyboard::Key::Space).
// MinGW needs -lws2_32, and an older Linux -pthread. To leave it out of a release, put #ifndef NDEBUG around it.
//
// It talks to 127.0.0.1 and to no other address, and from then on it only answers what it is asked.
#ifndef TAKETURN_HPP
#define TAKETURN_HPP
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <functional>
#include <iterator>
#include <map>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <type_traits>
#include <utility>
#include <vector>

// This line of your code, as "hop.cpp:88", for crashed() and Error.
#define TAKETURN_HERE (std::string(__FILE__) + ":" + std::to_string(__LINE__))

namespace taketurn {

// A JSON value. An object is written {{"x", 1}, {"over", false}}, and a list is a std::vector or any other container.
// A vector of your library goes in as it is: two numbers are told as x and z, three as x, y and z.
class Json {
public:
    enum class Is { null, yes_no, number, text, list, object, not_yet };
    using Items = std::vector<std::pair<std::string, Json>>;
    template <bool right> using If = std::enable_if_t<right, int>;

    Json(Is what = Is::null) : is_(what) {}
    Json(std::nullptr_t) {}
    Json(const char* value) : is_(Is::text), text_(value) {}
    Json(std::string value) : is_(Is::text), text_(std::move(value)) {}
    Json(std::initializer_list<std::pair<std::string, Json>> values) : is_(Is::object), items_(values) {}
    template <class N, If<std::is_arithmetic_v<N>> = 0> Json(N value) : number_(static_cast<double>(value)) {
        is_ = std::is_same_v<N, bool> ? Is::yes_no : std::isfinite(number_) ? Is::number : Is::null;
        if constexpr (std::is_integral_v<N>) text_ = std::to_string(value);
    }
    template <class V, If<sizeof(V) == 2 * sizeof(V::x)> = 0> Json(const V& v) : Json({{"x", v.x}, {"z", v.y}}) {}
    template <class V, If<sizeof(V) == 3 * sizeof(V::x)> = 0> Json(const V& v) : Json({{"x", v.x}, {"y", v.y}, {"z", v.z}}) {}
    template <class V, If<sizeof(V) == 2 * sizeof(V::X)> = 0> Json(const V& v) : Json({{"x", v.X}, {"z", v.Y}}) {}  // Unreal's
    template <class V, If<sizeof(V) == 3 * sizeof(V::X)> = 0> Json(const V& v) : Json({{"x", v.X}, {"y", v.Y}, {"z", v.Z}}) {}
    template <class L, class = decltype(std::begin(std::declval<const L&>())), If<!std::is_convertible_v<const L&, std::string>> = 0>
    Json(const L& values) : is_(Is::list) { for (const auto& value : values) push(value); }

    // Reading never fails. What is not there is null, 0, "" or false.
    const Json& operator[](const std::string& key) const;
    template <class N = double> N number() const { return is_ == Is::number ? static_cast<N>(number_) : N(); }
    std::string text() const { return is_ == Is::text ? text_ : ""; }
    bool yes() const { return is_ == Is::yes_no && number_ != 0; }
    bool is(Is what) const { return is_ == what; }
    bool whole() const { return is_ == Is::number && !text_.empty(); }  // was it written without a point?
    const Items& items() const { return items_; }                       // of an object or a list, whose keys are ""

    Json& set(const std::string& key, Json value);
    Json& push(Json value) { return items_.emplace_back("", std::move(value)), *this; }
    std::string dump() const;
    static bool parse(const std::string& text, Json& out);  // false when it is not JSON. Safe on any text

private:
    friend struct Reader;
    Is is_ = Is::null;
    double number_ = 0;
    std::string text_;  // a whole number is kept as it was written, so that an id goes back as it came
    Items items_;
};

// A reset that needs more frames, such as one that loads a level, answers this and is asked again on the next frame.
inline Json not_yet() { return Json::Is::not_yet; }

// An error that knows its place: throw taketurn::Error("no such level", TAKETURN_HERE). C++ does not tell the line of
// any other exception. When nobody catches one, TakeTurn shows its what(), and null for "where".
struct Error : std::runtime_error {
    std::string where;
    Error(const std::string& message, const std::string& place) : std::runtime_error(message), where(place) {}
};

class Endpoint {
public:
    using Run = std::function<Json(const Json& args)>;
    // Fill these in before start().
    std::string name = "My Game", version = "1.0.0";
    Json about = Json::Is::object;                      // what a value means, in a few words
    std::function<Json()> state;                        // what a good player looks at. null while a level loads
    std::string title;                                  // the window's title, when it is not the name
    std::function<void(const std::string&)> set_title;  // when two windows look the same, the host asks for a mark in it
    std::function<void(const std::string&)> log;        // stderr when it is empty. It is called on another thread

    Endpoint() = default;
    Endpoint(const Endpoint&) = delete;
    ~Endpoint() { stop(); }

    // What the player can do. args are {{"seed", 1}, {"who", "string"}}: a number to start from, a type for one that must
    // be given, or a JSON schema. A run that cannot do it answers {{"error", "why"}}. The same name again replaces it.
    void action(const std::string& called, const std::string& what, const Json& args, Run run) { add(Kind::action, called, what, args, run); }
    // The same for a tester. Every game needs one that is called "reset".
    void tool(const std::string& called, const std::string& what, const Json& args, Run run) { add(Kind::tool, called, what, args, run); }
    // Walking: a number from -1 to 1 for each axis, which holds until it is changed. Read it with axis().
    void stick(const std::string& called, const std::string& what, const std::vector<std::string>& axes = {"x"});
    // One press. seconds: how long it stays down, when a rule does not say. Read it with down() or pressed().
    void button(const std::string& called, const std::string& what, double seconds = 0.1);
    float axis(const std::string& of) const { return down(of) ? held_.at(of).value : 0; }
    bool down(const std::string& button) const { return held_.count(button) > 0; }
    bool pressed(const std::string& button) const { return down(button) && held_.at(button).since == frame_; }  // for one frame

    static bool wanted(const std::string& command_line);  // was the game started for TakeTurn?
    void start(const std::string& command_line);
    void start(int argc, const char* const* argv);
    void stop();
    void frame();  // once a frame, on the game's thread, also while the game is paused

    // An error that you caught: crashed(error.what(), TAKETURN_HERE). The first one wins, and later ones are counted.
    void crashed(const std::string& message, const std::string& where = "");
    // The same for one that ends the program: it holds the end back until TakeTurn has read it, 1 s at most. An exception
    // that nobody catches comes here by itself (with MSVC, on the thread of start()). A segfault and abort() do not.
    void died(const std::string& message, const std::string& where = "");

private:
    using Clock = std::chrono::steady_clock;
    enum class Kind { action, tool, own };
    enum class How { served, failed, refused };
    struct Tool { Kind kind; std::string name, about; Json args; Run run; };
    struct Held { float value; Clock::time_point until; unsigned long long since; };
    struct Call { Json message, reply; bool begun = false, ran = false, done = false; };

    void add(Kind kind, const std::string& called, const std::string& what, const Json& args, const Run& run);
    void add_own();
    const Tool* find(const std::string& called) const;
    Json reset(const Json& args);
    void let_go();
    Json describe() const;
    Json answer(const Json& message);
    void live();
    Json find_host(const std::string& page, int tries);
    How talk(const Json& found);
    Json read(const Json& message, bool under_state);
    Json on_game(class Line& line, const Json& message);

    // The game's thread only.
    std::vector<Tool> tools_;
    std::map<std::string, Held> held_;
    unsigned long long frame_ = 0;
    bool moved_ = false;  // the action "move" was asked for
    // Both threads, under the lock.
    std::mutex lock_;
    std::condition_variable changed_;
    std::shared_ptr<Call> call_;
    std::shared_ptr<const Json> last_;
    Json crash_;
    std::string shown_, mark_;
    bool connected_ = false, let_go_ = false, ending_ = false, told_ = false;
    std::atomic<bool> stop_{false};
    std::thread thread_;
};

}  // namespace taketurn
#endif  // TAKETURN_HPP

#ifdef TAKETURN_IMPLEMENTATION
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <exception>
#include <locale>
#include <random>
#include <sstream>
#ifdef _WIN32
#include <winsock2.h>
#ifdef _MSC_VER
#pragma comment(lib, "ws2_32")
#endif
#else
#include <cerrno>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <sys/socket.h>
#include <unistd.h>
#endif
#if defined(__cpp_exceptions) || defined(_CPPUNWIND)
#define TAKETURN_EXCEPTIONS
#endif

namespace taketurn {

using Is = Json::Is;
using std::chrono::milliseconds;
using Lock = std::unique_lock<std::mutex>;

// --- JSON ---

const Json& Json::operator[](const std::string& key) const {
    static const Json nothing;
    for (auto one = items_.rbegin(); is_ == Is::object && one != items_.rend(); ++one)
        if (one->first == key) return one->second;
    return nothing;
}

Json& Json::set(const std::string& key, Json value) {
    for (auto& one : items_)
        if (one.first == key) return one.second = std::move(value), *this;
    return items_.emplace_back(key, std::move(value)), *this;
}

// How many bytes the UTF-8 letter at `i` has, or 0 when it is broken.
static std::size_t letter(const std::string& s, std::size_t i) {
    const auto at = [&](std::size_t n) { return i + n < s.size() ? static_cast<unsigned char>(s[i + n]) : 0u; };
    const unsigned a = at(0), b = at(1);
    const std::size_t size = a < 0x80 ? 1 : a < 0xC2 ? 0 : a < 0xE0 ? 2 : a < 0xF0 ? 3 : a < 0xF5 ? 4 : 0;
    for (std::size_t n = 1; n < size; n++)
        if ((at(n) & 0xC0) != 0x80) return 0;
    return (a == 0xE0 && b < 0xA0) || (a == 0xED && b > 0x9F) || (a == 0xF0 && b < 0x90) || (a == 0xF4 && b > 0x8F) ? 0 : size;
}

static std::string quoted(const std::string& text) {
    std::string out = "\"";
    for (std::size_t i = 0, size = 0; i < text.size(); i += size > 0 ? size : 1) {
        size = letter(text, i);
        const char c = text[i];
        if (size == 0) out += "\\ufffd";  // one broken letter would end the whole connection
        else if (c == '"' || c == '\\') (out += '\\') += c;
        else if (size == 1 && c < 0x20) ((out += "\\u00") += "01"[c / 16]) += "0123456789abcdef"[c % 16];
        else out.append(text, i, size);
    }
    return out + '"';
}

std::string Json::dump() const {
    std::ostringstream out;
    if (is_ == Is::yes_no) out << (number_ != 0 ? "true" : "false");
    else if (is_ == Is::text) out << quoted(text_);
    else if (is_ == Is::number && text_.empty()) {
        out.imbue(std::locale::classic());  // some languages write a comma
        out.precision(15);
        out << (std::fabs(number_) < 1e11 ? std::round(number_ * 10000) / 10000 + 0.0 : number_);  // four decimals are enough
    } else if (is_ == Is::number) out << text_;
    else if (is_ == Is::list || is_ == Is::object) {
        const char* before = is_ == Is::list ? "[" : "{";
        for (const auto& [key, value] : items_) out << std::exchange(before, ",") << (is_ == Is::object ? quoted(key) + ":" : "") << value.dump();
        out << (items_.empty() ? before : "") << (is_ == Is::list ? "]" : "}");
    } else out << "null";
    return out.str();
}

struct Reader {
    const std::string& s;
    std::size_t i = 0;

    char now() const { return i < s.size() ? s[i] : '\0'; }
    bool eat(char c) { return i < s.size() && s[i] == c && ++i; }
    bool eat(const std::string& word) { return s.compare(i, word.size(), word) == 0 && (i += word.size()); }
    bool space() { while (eat(' ') || eat('\t') || eat('\n') || eat('\r')) {} return true; }
    bool digits() {
        const std::size_t from = i;
        while (now() >= '0' && now() <= '9') i++;
        return i > from;
    }

    bool value(Json& out, int deep) {
        space();
        if (now() == '"') return out = Is::text, text(out.text_);
        if (now() == '{' || now() == '[') return deep < 64 && many(out, deep);  // no text can use up the stack
        if (eat("null")) return out = Is::null, true;
        if (eat("true")) return out = true, true;
        if (eat("false")) return out = false, true;
        const std::size_t from = i;
        eat('-');
        if (!eat('0') && !digits()) return false;
        const std::size_t whole = i;
        if (eat('.') && !digits()) return false;
        if ((eat('e') || eat('E')) && (eat('-') || eat('+'), !digits())) return false;
        const std::string written = s.substr(from, i - from);
        std::istringstream in(written);
        in.imbue(std::locale::classic());
        out = Is::number;
        if (whole == i) out.text_ = written;
        return in >> out.number_ && std::isfinite(out.number_);
    }

    bool many(Json& out, int deep) {
        const bool object = s[i++] == '{';
        const char end = object ? '}' : ']';
        out = object ? Is::object : Is::list;
        if (space() && eat(end)) return true;
        do {
            auto& [key, one] = out.items_.emplace_back();
            if (object && !(space() && text(key) && space() && eat(':'))) return false;
            if (!value(one, deep + 1)) return false;
        } while (space() && eat(','));
        return eat(end);
    }

    int hex() {  // four digits, or -1
        int out = 0;
        for (int n = 0; n < 4; n++, i++) {
            const std::size_t digit = i < s.size() ? std::string("0123456789abcdefABCDEF").find(s[i]) : std::string::npos;
            if (digit == std::string::npos) return -1;
            out = out * 16 + static_cast<int>(digit < 16 ? digit : digit - 6);
        }
        return out;
    }

    bool text(std::string& out) {
        if (!eat('"')) return false;
        while (i < s.size()) {
            const char c = s[i++];
            if (c == '"' || static_cast<unsigned char>(c) < 0x20) return c == '"';
            if (c != '\\') { out += c; continue; }
            const std::size_t plain = std::string("\"\\/bfnrt").find(now());
            if (plain != std::string::npos) { out += "\"\\/\b\f\n\r\t"[plain]; i++; continue; }
            int one = eat('u') ? hex() : -1;
            if (one < 0) return false;
            const std::size_t back = i;
            if (one >= 0xD800 && one < 0xDC00 && eat("\\u")) {  // a letter in two halves
                const int two = hex();
                if (two >= 0xDC00 && two < 0xE000) one = 0x10000 + (one - 0xD800) * 1024 + two - 0xDC00;
                else i = back;
            }
            if (one >= 0xD800 && one < 0xE000) one = 0xFFFD;  // half a letter
            const int more = one < 0x80 ? 0 : one < 0x800 ? 1 : one < 0x10000 ? 2 : 3;
            out += static_cast<char>(more == 0 ? one : (0xFF00 >> (more + 1) & 0xFF) | one >> 6 * more);
            for (int n = more - 1; n >= 0; n--) out += static_cast<char>(0x80 | (one >> 6 * n & 63));
        }
        return false;
    }
};

bool Json::parse(const std::string& text, Json& out) {
    Reader reader{text};
    return reader.value(out, 0) && reader.space() && reader.i == text.size();
}

// --- The socket ---

constexpr std::size_t LIMIT = 1 << 20;  // the longest message the host may send
constexpr int WAIT = 5000;              // how long one step of connecting may take (ms)
constexpr int SLICE = 50;               // how long the thread sleeps before it looks whether the game ends (ms)

// One WebSocket frame from us. A client has to mask what it sends.
static std::string frame_of(int kind, const std::string& body, std::uint32_t mask) {
    const std::uint64_t size = body.size();
    const int bytes = size < 126 ? 0 : size < 65536 ? 2 : 8;
    std::string out = {static_cast<char>(0x80 | kind), static_cast<char>(0x80 | (bytes == 0 ? size : bytes == 2 ? 126 : 127))};
    for (int n = bytes - 1; n >= 0; n--) out += static_cast<char>(size >> 8 * n & 255);
    for (int n = 0; n < 4; n++) out += static_cast<char>(mask >> 8 * n & 255);
    for (std::size_t i = 0; i < size; i++) out += static_cast<char>(body[i] ^ static_cast<char>(mask >> 8 * (i % 4) & 255));
    return out;
}

struct Frames {
    std::string parts;
    int part_of = 0;

    // Takes one message off the front of `in`. 1: here it is. 0: it is not whole yet. -1: this is no WebSocket.
    int next(std::string& in, int& kind, std::string& out) {
        while (in.size() >= 2) {
            const auto byte = [&](std::size_t i) { return static_cast<unsigned char>(in[i]); };
            const int op = byte(0) & 15;
            const bool last = byte(0) >= 128, control = op >= 8;
            std::uint64_t size = byte(1);
            const std::size_t head = size == 126 ? 4 : size == 127 ? 10 : 2;
            // We asked for no extension, a server does not mask, and a ping or a close is short and in one piece.
            if ((byte(0) & 0x70) || size >= 128 || (op > 2 && op < 8) || op > 10 || (control && (!last || head > 2))) return -1;
            if (!control && (op == 0) != (part_of != 0)) return -1;
            if (in.size() < head) return 0;
            if (head > 2) size = 0;
            for (std::size_t i = 2; i < head; i++) size = size << 8 | byte(i);
            if (size > LIMIT - parts.size()) return -1;
            if (in.size() < head + size) return 0;
            const std::string body = in.substr(head, static_cast<std::size_t>(size));
            in.erase(0, head + body.size());
            if (control) return kind = op, out = body, 1;
            if (op != 0) part_of = op;
            parts += body;
            if (last) return kind = std::exchange(part_of, 0), out = std::exchange(parts, ""), 1;
        }
        return 0;
    }
};

#ifdef _WIN32
static bool later() { return WSAGetLastError() == WSAEWOULDBLOCK; }
static int poll(pollfd* one, int many, int ms) { return WSAPoll(one, static_cast<ULONG>(many), ms); }
static void unblock(SOCKET socket) { u_long on = 1; ioctlsocket(socket, FIONBIO, &on); }
#else
using SOCKET = int;
constexpr SOCKET INVALID_SOCKET = -1;
static bool later() { return errno == EAGAIN || errno == EINTR || errno == EINPROGRESS; }
static void unblock(SOCKET socket) { ::fcntl(socket, F_SETFL, O_NONBLOCK); }
static void closesocket(SOCKET socket) { ::close(socket); }
#endif

// One connection to this computer. It never waits for longer than it was told.
class Line {
public:
    std::string in;
    std::deque<std::string> messages;

    explicit Line(const std::atomic<bool>& stop) : stop_(stop) {}
    ~Line() { if (socket_ != INVALID_SOCKET) closesocket(socket_); }

    // Connects and asks for `path`. An open port here answers at once, and Windows takes 2 s to say that one is closed.
    bool ask(int port, const std::string& path, const std::string& more) {
        socket_ = ::socket(AF_INET, SOCK_STREAM, 0);
        if (socket_ == INVALID_SOCKET) return false;
        unblock(socket_);
        const int on = 1;
        setsockopt(socket_, IPPROTO_TCP, TCP_NODELAY, reinterpret_cast<const char*>(&on), sizeof on);
#ifdef SO_NOSIGPIPE
        setsockopt(socket_, SOL_SOCKET, SO_NOSIGPIPE, &on, sizeof on);  // the Mac's MSG_NOSIGNAL
#endif
        sockaddr_in to{};
        to.sin_family = AF_INET;
        to.sin_port = htons(static_cast<std::uint16_t>(port));
        to.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        if (::connect(socket_, reinterpret_cast<const sockaddr*>(&to), sizeof to) != 0 && (!later() || !ready(POLLOUT, 100))) return false;
        return send("GET " + path + " HTTP/1.1\r\nHost: 127.0.0.1:" + std::to_string(port) + "\r\nOrigin: http://127.0.0.1\r\n" + more + "\r\n\r\n");
    }

    // Sec-WebSocket-Accept in the answer is not checked. That takes SHA-1, and it only shows that no cache answered for
    // the server. Here there is nothing in between, and the host has to know the session a moment later.
    bool open(int port, const std::string& path) {
        std::string key;  // 16 random bytes in base64: the last letter holds only two bits
        for (int n = 0; n < 21; n++) key += "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"[random_() % 64];
        key += "AQgw"[random_() % 4];
        if (!ask(port, path, "Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " + key + "==")) return false;
        std::size_t head = 0;
        for (int left = WAIT / SLICE; (head = in.find("\r\n\r\n")) == std::string::npos; left--)
            if (!more(SLICE) || stop_ || left == 0) return false;
        const bool right = in.compare(0, 12, "HTTP/1.1 101") == 0;
        in.erase(0, head + 4);
        return right;
    }

    // Waits up to `ms` for bytes and puts them at the end of `in`. False at the end of the connection.
    bool more(int ms) {
        if (!ready(POLLIN, ms)) return true;
        char part[16384];
        const auto got = ::recv(socket_, part, sizeof part, 0);
        if (got > 0) in.append(part, static_cast<std::size_t>(got));
        return got > 0 || (got < 0 && later());
    }

    // Puts what has come into `messages` and answers pings. False at the end of the connection.
    bool pump(int ms) {
        const bool open = more(ms);
        int kind = 0, got = 0;
        std::string body;
        while ((got = frames_.next(in, kind, body)) > 0) {
            if (kind == 8) return tell(8, body.substr(0, 2)), false;
            if (kind == 9) tell(10, body);
            if (kind < 3) messages.push_back(body);
        }
        return open && got == 0;
    }

    bool tell(int kind, const std::string& body) { return send(frame_of(kind, body, random_())); }

private:
    bool ready(short what, int ms) {
        pollfd one{socket_, what, 0};
        return poll(&one, 1, ms) > 0;
    }

    bool send(const std::string& bytes) {
#ifdef MSG_NOSIGNAL
        const int flags = MSG_NOSIGNAL;  // a closed connection must not end the game
#else
        const int flags = 0;
#endif
        for (std::size_t done = 0; done < bytes.size();) {
            const auto sent = ::send(socket_, bytes.data() + done, static_cast<int>(bytes.size() - done), flags);
            if (sent > 0) done += static_cast<std::size_t>(sent);
            else if (!later() || stop_) return false;
            else ready(POLLOUT, SLICE);
        }
        return true;
    }

    const std::atomic<bool>& stop_;
    SOCKET socket_ = INVALID_SOCKET;
    Frames frames_;
    std::random_device random_;
};

static std::string setting(const char* key) {
#ifdef _WIN32
    char value[2048];
    const DWORD size = GetEnvironmentVariableA(key, value, sizeof value);
    return size < sizeof value ? std::string(value, size) : "";
#else
    const char* value = std::getenv(key);
    return value ? value : "";
#endif
}

// --- The game's thread ---

#ifdef TAKETURN_EXCEPTIONS
static Endpoint* hooked = nullptr;
static std::terminate_handler before = nullptr;

// An exception that nobody caught ends the program here.
static void last_words() {
    std::string message = "std::terminate, without a std::exception", where;
    try {
        if (std::current_exception()) throw;
    } catch (const Error& error) {
        message = error.what(), where = error.where;
    } catch (const std::exception& error) {
        message = error.what();
    } catch (...) {}
    if (hooked) hooked->died(message, where);
    if (before) before();
    std::abort();
}
#endif

bool Endpoint::wanted(const std::string& command_line) {
    return command_line.find("?taketurn=1") != std::string::npos || !setting("TAKETURN_TTIC_URL").empty();
}

void Endpoint::start(int argc, const char* const* argv) {
    std::string all;
    for (int i = 1; i < argc; i++) all += std::string(argv[i]) + " ";
    start(all);
}

void Endpoint::start(const std::string& command_line) {
    if (thread_.joinable() || !wanted(command_line)) return;
    add_own();
    shown_ = title.empty() ? name : title;
    stop_ = false;
    thread_ = std::thread([this] { live(); });
#ifdef TAKETURN_EXCEPTIONS
    if (!hooked) hooked = this, before = std::set_terminate(last_words);
#endif
}

void Endpoint::stop() {
    if (!thread_.joinable()) return;
    stop_ = true;
    thread_.join();
    held_.clear();
#ifdef TAKETURN_EXCEPTIONS
    if (hooked == this) hooked = nullptr, std::set_terminate(before);
#endif
}

void Endpoint::frame() {
    if (!thread_.joinable()) return;
    Lock hold(lock_);
    const std::shared_ptr<Call> call = call_;
    if (call) call->begun = true;
    const bool alone = std::exchange(let_go_, false);
    const std::string window = (title.empty() ? name : title) + mark_;
    const bool same = window == shown_, look = connected_;
    hold.unlock();
    if (alone) let_go();
    if (!same && set_title) set_title(window);
    frame_++;
    for (auto one = held_.begin(); one != held_.end();) one = Clock::now() >= one->second.until ? held_.erase(one) : std::next(one);
    if (call && !call->ran) {
        call->reply = answer(call->message);
        call->ran = !call->reply.is(Is::not_yet);
    }
    // The state is copied before the answer goes out, so that the next read shows what the call has done.
    std::shared_ptr<const Json> now;
    if (look && (!call || call->ran)) now = std::make_shared<const Json>(state ? state() : Is::object);
    hold.lock();
    shown_ = window;
    if (now && now->is(Is::object)) last_ = now;
    if (call) call->done = call->ran;
    changed_.notify_all();
}

void Endpoint::stick(const std::string& called, const std::string& what, const std::vector<std::string>& axes) {
    Json args = Is::object;
    for (const auto& one : axes) args.set(one, 0.0);
    action(called, what, args, [this, axes](const Json& asked) {
        for (const auto& one : axes) held_[one] = {std::fmax(-1.f, std::fmin(asked[one].number<float>(), 1.f)), (Clock::time_point::max)(), frame_};
        return nullptr;
    });
}

void Endpoint::button(const std::string& called, const std::string& what, double seconds) {
    const Json args = {{"seconds", {{"type", "number"}, {"default", seconds}, {"minimum", 0.02}, {"maximum", 10}}}};
    action(called, what, args, [this, called](const Json& asked) {
        const milliseconds length(static_cast<int>(asked["seconds"].number() * 1000));
        held_.insert({called, {1, Clock::now() + length, frame_}});  // asked again while it is down: it is the same press
        return nullptr;
    });
}

void Endpoint::crashed(const std::string& message, const std::string& where) {
    const Lock hold(lock_);
    if (crash_.is(Is::object)) return void(crash_.set("more", crash_["more"].number<int>() + 1));
    const Json last = last_ ? *last_ : Json(), file = where.substr(where.find_last_of("/\\") + 1);
    crash_ = {{"message", message}, {"where", where.empty() ? Json() : file}, {"step", last["step"]}, {"t", last["time"]}};
    told_ = false;
}

void Endpoint::died(const std::string& message, const std::string& where) {
    crashed(message, where);
    Lock hold(lock_);
    if (!connected_ || std::exchange(ending_, true)) return;
    if (!changed_.wait_for(hold, std::chrono::seconds(1), [this] { return told_ || !connected_; })) return;
    hold.unlock();
    std::this_thread::sleep_for(milliseconds(50));  // the end of a program can throw away what is on its way
}

// --- The answers ---

static Json reply_to(const Json& message, const char* what, const Json& body) { return {{"jsonrpc", "2.0"}, {"id", message["id"]}, {what, body}}; }
static Json failure(const Json& message, int code, const std::string& why) { return reply_to(message, "error", {{"code", code}, {"message", why}}); }

// What a tool said, as the answer to its call.
static Json said_by_tool(const Json& message, const Json& said) {
    const Json body = said.is(Is::object) ? said : said.is(Is::null) ? Json(Is::object) : Json{{"value", said}};
    const bool failed = !body["error"].is(Is::null);
    const std::vector<Json> content = {Json{{"type", "text"}, {"text", failed ? body["error"].text() : body.dump()}}};
    return reply_to(message, "result", {{"content", content}, {"structuredContent", body}, {"isError", failed}});
}

// Fills in the defaults. Says what is wrong with the arguments, or "" when they are right.
static std::string wrong_with(const Json& schemas, Json& args) {
    static const std::map<std::string, Is> types = {{"number", Is::number}, {"integer", Is::number}, {"string", Is::text},
                                                    {"boolean", Is::yes_no}, {"array", Is::list}, {"object", Is::object}};
    for (const auto& [key, schema] : schemas.items()) {
        if (args[key].is(Is::null) && schema["default"].is(Is::null)) return "missing '" + key + "'";
        if (args[key].is(Is::null)) args.set(key, schema["default"]);
        const Json given = args[key], low = schema["minimum"], high = schema["maximum"];
        const std::string type = schema["type"].text(), must = "'" + key + "' must be ";
        const double value = given.number();
        if (types.count(type) && !given.is(types.at(type))) return must + "of type " + type;
        if (type == "integer" && (value != std::floor(value) || std::fabs(value) > 1e15)) return must + "of type integer";
        std::string words;
        bool among = schema["enum"].items().empty();
        for (const auto& [_, one] : schema["enum"].items()) {
            words += (words.empty() ? "" : ", ") + one.dump();
            among = among || one.dump() == given.dump();
        }
        if (!among) return must + "one of " + words;
        if (low.is(Is::number) && value < low.number()) return must + low.dump() + " or more";
        if (high.is(Is::number) && value > high.number()) return must + high.dump() + " or less";
    }
    return "";
}

void Endpoint::add(Kind kind, const std::string& called, const std::string& what, const Json& args, const Run& run) {
    Json schemas = Is::object;
    for (const auto& [key, given] : args.items()) {
        if (given.is(Is::object)) schemas.set(key, given);
        else if (given.is(Is::text)) schemas.set(key, {{"type", given}});
        else schemas.set(key, {{"type", given.whole() ? "integer" : given.is(Is::yes_no) ? "boolean" : "number"}, {"default", given}});
    }
    if (const Tool* old = find(called)) tools_[static_cast<std::size_t>(old - tools_.data())] = {kind, called, what, schemas, run};
    else tools_.push_back({kind, called, what, schemas, run});
}

const Endpoint::Tool* Endpoint::find(const std::string& called) const {
    for (const auto& one : tools_)
        if (one.name == called) return &one;
    return nullptr;
}

void Endpoint::add_own() {
    const Json none = Is::object;
    if (!find("reset")) tool("reset", "This game has none", none, [](const Json&) { return Json{{"error", "This game has no reset"}}; });
    add(Kind::own, "get_state", "The game now. describe explains it", none, nullptr);  // read() answers these two
    add(Kind::own, "taketurn.state", "get_state, under state", none, nullptr);
    add(Kind::own, "describe", "What each value and action means", none, [this](const Json&) { return describe(); });
    add(Kind::own, "set_acts", "Who presses", {{"acts", {{"type", "string"}, {"enum", std::vector<const char*>{"driver", "keys", "both"}}}}},
        [](const Json& args) { return Json{{"acts", args["acts"]}}; });
    add(Kind::own, "taketurn.readiness", "Can it take a reset?", none, [this](const Json&) {
        return state && !state().is(Is::object) ? Json{{"ready", false}, {"detail", "loading"}} : Json{{"ready", true}};
    });
    add(Kind::own, "taketurn.reset", "reset, by seed", {{"seed", 0}}, [this](const Json& given) {
        Json args = given;
        const std::string wrong = wrong_with(find("reset")->args, args);
        const Json said = wrong.empty() ? reset(args) : Json{{"error", wrong}};
        return said.is(Is::not_yet) || !said["error"].is(Is::null) ? said : Json{{"reset", true}};
    });
}

// A "move" of the game's own is called with its defaults, when it has them all: they mean "stand still".
void Endpoint::let_go() {
    held_.clear();
    const Tool* own = std::exchange(moved_, false) ? find("move") : nullptr;
    Json still = Is::object;
    if (!own || !wrong_with(own->args, still).empty()) return;
    const Run run = own->run;
#ifdef TAKETURN_EXCEPTIONS
    try {
        run(still);
    } catch (const std::exception& error) {
        std::fprintf(stderr, "TakeTurn: %s\n", error.what());
    }
#else
    run(still);
#endif
}

Json Endpoint::reset(const Json& args) {
    let_go();
    const Run run = find("reset")->run;  // a copy, because a new level may set its tools again
    const Json said = run(args);
    const Lock hold(lock_);
    if (!said.is(Is::not_yet)) crash_ = Json();
    return said;
}

Json Endpoint::describe() const {
    Json actions = Is::object, tools = Is::object;
    for (const auto& one : tools_)
        if (one.kind != Kind::own) (one.kind == Kind::action ? actions : tools).set(one.name, {{"about", one.about}, {"args", one.args}});
    return {{"name", name}, {"version", version}, {"about", about}, {"actions", actions}, {"tools", tools},
            {"profile", std::vector<const char*>{"taketurn.readiness", "taketurn.state", "taketurn.reset"}},
            {"notes", std::vector<const char*>{"State moves between two reads unless the game is paused or over."}}};
}

Json Endpoint::answer(const Json& message) {
    const std::string method = message["method"].text(), called = message["params"]["name"].text();
    if (method == "resources/list") return reply_to(message, "result", {{"resources", Is::list}});
    if (method == "tools/list") {
        Json list = Is::list;
        for (const auto& one : tools_) {
            Json required = Is::list;
            for (const auto& [key, schema] : one.args.items())
                if (schema["default"].is(Is::null)) required.push(key);
            list.push({{"name", one.name}, {"description", one.about}, {"inputSchema", {{"type", "object"}, {"properties", one.args}, {"required", required}}}});
        }
        return reply_to(message, "result", {{"tools", list}});
    }
    const Tool* one = find(called);
    if (method != "tools/call") return failure(message, -32601, "Method not found: " + method);
    if (!one) return failure(message, -32601, "Tool not found: " + called);
    Json args = message["params"]["arguments"];
    if (args.is(Is::null)) args = Is::object;
    const std::string wrong = args.is(Is::object) ? wrong_with(one->args, args) : "'arguments' must be of type object";
    if (!wrong.empty()) return failure(message, -32602, "Invalid params: " + wrong);
    moved_ = moved_ || called == "move";
    const Run run = called == "reset" ? [this](const Json& asked) { return reset(asked); } : one->run;
#ifdef TAKETURN_EXCEPTIONS
    try {
        const Json said = run(args);
        return said.is(Is::not_yet) ? said : said_by_tool(message, said);
    } catch (const std::exception& error) {
        return said_by_tool(message, {{"error", error.what()}});
    }
#else
    const Json said = run(args);
    return said.is(Is::not_yet) ? said : said_by_tool(message, said);
#endif
}

// --- The socket's thread ---

void Endpoint::live() {
#ifdef _WIN32
    WSADATA unused;
    if (WSAStartup(MAKEWORD(2, 2), &unused) != 0) return;
#endif
    const std::string url = setting("TAKETURN_TTIC_URL");  // the TakeTurn library says where to connect in this way
    if (!url.empty()) talk({{"url", url}, {"session", setting("TAKETURN_TTIC_SESSION")}, {"token", setting("TAKETURN_TTIC_TOKEN")}});
    std::random_device random;
    const std::string page = std::to_string(random()) + std::to_string(random());
    for (int tries = 1; url.empty() && !stop_;) {
        const Json found = find_host(page, tries);
        const std::string error = found["error"].text();
        int pause = 1000;                // a command waits three seconds for a game that is looking for its host
        if (error == "replaced") break;  // a newer window of the game has the connection
        if (error == "ambiguous") {      // two windows have the same title, so the host asks for a mark in ours
            const Lock hold(lock_);
            mark_ = " " + found["code"].text();
            pause = 250;
        }
        if (found["url"].is(Is::text)) {
            const How how = talk(found);
            if (how == How::refused) break;
            pause = how == How::served || tries < 3 ? 250 : 2000;
            tries = how == How::served ? 1 : tries < 3 ? tries + 1 : 3;
        }
        for (; pause > 0 && !stop_; pause -= SLICE) std::this_thread::sleep_for(milliseconds(SLICE));
    }
#ifdef _WIN32
    WSACleanup();
#endif
}

Json Endpoint::find_host(const std::string& page, int tries) {
    const auto encoded = [](const std::string& text) {
        std::string out;
        for (const char c : text) {
            const int byte = static_cast<unsigned char>(c);
            if ((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9')) out += c;
            else ((out += '%') += "0123456789ABCDEF"[byte / 16]) += "0123456789ABCDEF"[byte % 16];
        }
        return out;
    };
#ifdef _WIN32
    const auto pid = GetCurrentProcessId();
#else
    const auto pid = ::getpid();
#endif
    Lock hold(lock_);
    const std::string path = "/connect?name=" + encoded(name) + "&title=" + encoded(shown_) + "&page=" + page +
                             "&try=" + std::to_string(tries) + "&pid=" + std::to_string(pid);
    hold.unlock();
    const int given = std::atoi(setting("TAKETURN_PORT").c_str());
    for (int port = given ? given : 47800; port <= (given ? given : 47809) && !stop_; port++) {
        Line line(stop_);
        bool open = line.ask(port, path, "Connection: close");
        for (int left = 2 * WAIT / SLICE; left > 0 && open && !stop_; left--) {
            open = line.more(SLICE);
            const std::size_t head = line.in.find("\r\n\r\n");
            Json found;  // the answer is whole as soon as it reads as JSON
            if (head == std::string::npos || !Json::parse(line.in.substr(head + 4), found)) continue;
            if (found["url"].is(Is::text) || found["error"].is(Is::text)) return found;
            break;
        }
    }
    return {};
}

// One connection, from dialing to its end.
Endpoint::How Endpoint::talk(const Json& found) {
    const std::string url = found["url"].text(), here = "ws://127.0.0.1:";
    const std::size_t slash = url.find('/', here.size());
    if (url.compare(0, here.size(), here) != 0 || slash == std::string::npos || url.find_first_of(" \r\n") != std::string::npos) return How::refused;
    Line line(stop_);
    if (!line.open(std::atoi(url.c_str() + here.size()), url.substr(slash))) return How::failed;
    line.tell(1, Json{{"jsonrpc", "2.0"}, {"id", 1}, {"method", "taketurn/register"}, {"params", {
        {"sessionId", found["session"]}, {"token", found["token"]}, {"protocolVersion", std::vector<int>{1}},
        {"application", {{"name", name}, {"version", version}, {"language", "cpp"}}}}}}.dump());
    const auto until = Clock::now() + milliseconds(WAIT);
    bool registered = false, open = true;
    while (!stop_ && (open || !line.messages.empty()) && (registered || Clock::now() < until)) {
        if (line.messages.empty()) { open = line.pump(SLICE); continue; }
        Json message;
        const bool right = Json::parse(line.messages.front(), message);
        line.messages.pop_front();
        if (right && message["method"].is(Is::text) && !message["id"].is(Is::null)) {
            const std::string tool = message["method"].text() == "tools/call" ? message["params"]["name"].text() : "";
            const bool looks = tool == "get_state" || tool == "taketurn.state";
            const Json reply = looks ? read(message, tool != "get_state") : on_game(line, message), body = reply["result"]["structuredContent"];
            const bool sent = line.tell(1, reply.dump());
            const Lock hold(lock_);
            if (looks && sent) told_ = !body["crash"].is(Is::null) || !body["state"]["crash"].is(Is::null);
            changed_.notify_all();
        } else if (right && !message["method"].is(Is::text) && !registered) {
            if (message["result"]["status"].text() != "registered") {
                if (message["error"]["code"].number() != -32600) return How::failed;
                const std::string why = "TakeTurn: the host refused this game: " + message["error"]["message"].text();
                if (log) log(why);
                else std::fprintf(stderr, "%s\n", why.c_str());
                return How::refused;
            }
            const Lock hold(lock_);
            registered = connected_ = true;
            last_.reset();
            mark_.clear();
        }
    }
    if (open) line.tell(8, "");
    const Lock hold(lock_);
    connected_ = false;
    let_go_ = true;
    changed_.notify_all();
    return registered ? How::served : How::failed;
}

// get_state, from the last frame's copy, without waiting for the game.
Json Endpoint::read(const Json& message, bool under_state) {
    Lock hold(lock_);
    changed_.wait_for(hold, milliseconds(WAIT), [this] { return last_ || !crash_.is(Is::null) || stop_; });
    Json now = last_ ? *last_ : Json(Is::object);
    now.set("crash", crash_);
    return said_by_tool(message, under_state ? Json{{"state", now}} : now);
}

// Gives the message to the next frame and waits for its answer. Pings are answered meanwhile.
Json Endpoint::on_game(Line& line, const Json& message) {
    const auto call = std::make_shared<Call>();
    call->message = message;
    const auto asked = Clock::now();
    Lock hold(lock_);
    call_ = call;
    for (bool open = true; open && !ending_ && !stop_ && Clock::now() < asked + std::chrono::seconds(call->begun ? 60 : 5);) {
        changed_.wait_for(hold, milliseconds(SLICE));
        if (call->done) return call_.reset(), call->reply;
        hold.unlock();
        open = line.pump(0);
        hold.lock();
    }
    call_.reset();
    return said_by_tool(message, {{"error", ending_ ? "The game has crashed" : call->begun ? "The game did not finish this" : "The game drew no frame in 5 seconds"}});
}

}  // namespace taketurn
#endif  // TAKETURN_IMPLEMENTATION
