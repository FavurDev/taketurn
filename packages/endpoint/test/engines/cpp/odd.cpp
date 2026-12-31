// The JSON reader and the WebSocket frames, on odd input.
#define TAKETURN_IMPLEMENTATION
#include "taketurn.hpp"

#include <cstdio>
#include <limits>

using taketurn::Json;
static int failed = 0, passed = 0;

static void check(const std::string& what, bool right) {
    (right ? passed : failed)++;
    if (!right) std::printf("FAIL %s\n", what.c_str());
}

static void becomes(const std::string& text, const std::string& wanted) {
    Json out;
    const bool right = Json::parse(text, out);
    check(text.substr(0, 40) + "   saw: " + (right ? out.dump().substr(0, 80) : "refused"), right && out.dump() == wanted);
}

static void refused(const std::string& text) {
    Json out;
    check("refuses " + text.substr(0, 40), !Json::parse(text, out));
}

struct P2 { float x, y; };
struct P3 { double X, Y, Z; };
struct Box { float x, y, w, h; };

int main() {
    becomes(" { \"a\" : [ 1 , 2.5 , -0 , 1e3, 1E-2, true, false, null, \"\" ] } ", "{\"a\":[1,2.5,-0,1000,0.01,true,false,null,\"\"]}");
    becomes("[]", "[]");
    becomes("{}", "{}");
    becomes("12345678901234567890", "12345678901234567890");  // an id goes back as it came
    becomes("\"\\u0041\\u00e9\\u20ac\\ud83d\\ude00\"", "\"A\xC3\xA9\xE2\x82\xAC\xF0\x9F\x98\x80\"");
    becomes("\"\\ud83d\"", "\"\xEF\xBF\xBD\"");
    becomes("\"\\ud83dx\"", "\"\xEF\xBF\xBDx\"");
    becomes("\"\\ud83d\\u0041\"", "\"\xEF\xBF\xBD" "A\"");
    becomes("\"\\ude00\\ud83d\\ude00\"", "\"\xEF\xBF\xBD\xF0\x9F\x98\x80\"");
    becomes("\"\\\"\\\\\\/\\b\\f\\n\\r\\t\\u0000\"", "\"\\\"\\\\/\\u0008\\u000c\\u000a\\u000d\\u0009\\u0000\"");
    becomes("\"\xFF\xC3\"", "\"\\ufffd\\ufffd\"");  // broken UTF-8 never leaves
    becomes("\"\xED\xA0\x80\"", "\"\\ufffd\\ufffd\\ufffd\"");
    becomes("{\"a\":1,\"a\":2}", "{\"a\":1,\"a\":2}");
    for (const char* bad : {"", " ", "{", "[", "\"", "[1,]", "{\"a\":}", "{\"a\"}", "{a:1}", "{,}", "[1 2]", "01", "-", "1.", ".5", "1e", "1e+", "+1", "nul", "tru",
                            "\"\\x\"", "\"\\u12\"", "\"\\u12g4\"", "\"\\ud83d\\u12\"", "\"\\", "\"\\u", "\"a\nb\"", "1 1", "{}x", "NaN", "Infinity", "1e999", "]", "}", "'a'", "\"\\ud83d\\"})
        refused(bad);
    refused(std::string("1\0", 2));
    refused(std::string(100000, '['));
    refused(std::string(65, '[') + std::string(65, ']'));
    becomes(std::string(60, '[') + std::string(60, ']'), std::string(60, '[') + std::string(60, ']'));

    Json twice;
    Json::parse("{\"a\":1,\"a\":2,\"b\":\"x\"}", twice);
    check("the last of two keys counts", twice["a"].number() == 2 && twice["none"]["deeper"].is(Json::Is::null) && twice["b"]["c"].text().empty());
    const double inf = std::numeric_limits<double>::infinity();
    check("numbers", Json{{"a", 0.1f}, {"b", inf}, {"c", -inf}, {"d", std::nan("")}, {"e", -0.00001}, {"f", 1234567.891}, {"g", 1e20}, {"h", ~0ull}}.dump() ==
                         "{\"a\":0.1,\"b\":null,\"c\":null,\"d\":null,\"e\":0,\"f\":1234567.891,\"g\":1e+20,\"h\":18446744073709551615}");
    std::vector<P2> many = {{1, 2}, {3, 4.5f}};
    const int plain[] = {1, 2};
    check("vectors and lists", Json{{"p", P2{1, 2}}, {"q", P3{1, 2, 3}}, {"many", many}, {"plain", plain}, {"flags", std::vector<bool>{true, false}}}.dump() ==
                                   "{\"p\":{\"x\":1,\"z\":2},\"q\":{\"x\":1,\"y\":2,\"z\":3},\"many\":[{\"x\":1,\"z\":2},{\"x\":3,\"z\":4.5}],\"plain\":[1,2],\"flags\":[true,false]}");
    check("a rectangle is no vector", !std::is_constructible_v<Json, Box>);
    check("one key, and text for text", Json{{"a", "b"}}.dump() == "{\"a\":\"b\"}" && Json{{"a", {{"b", "c"}}}}.dump() == "{\"a\":{\"b\":\"c\"}}");

    // Every beginning of a message, and every message with one byte changed: it may refuse, and must come back.
    const std::string whole = "{\"id\":\"a-1\",\"params\":{\"name\":\"m\\u00e9\\ud83d\\ude00\",\"arguments\":{\"x\":-1.5e2,\"l\":[true,null]}}}";
    Json out;
    for (std::size_t i = 0; i < whole.size(); i++) {
        check("half a message is refused", !Json::parse(whole.substr(0, i), out));
        for (int c = 0; c < 256; c++) {
            std::string odd = whole;
            odd[i] = static_cast<char>(c);
            if (Json::parse(odd, out)) check("what it wrote reads again", Json::parse(out.dump(), out));
        }
    }

    // --- Frames ---
    const auto from_server = [](int first, const std::string& body, int bytes = -1) {
        if (bytes < 0) bytes = body.size() < 126 ? 0 : body.size() < 65536 ? 2 : 8;
        std::string bits(1, static_cast<char>(first));
        bits += static_cast<char>(bytes == 0 ? body.size() : bytes == 2 ? 126 : 127);
        for (int n = bytes - 1; n >= 0; n--) bits += static_cast<char>(static_cast<unsigned long long>(body.size()) >> 8 * n & 255);
        return bits + body;
    };
    int kind = 0;
    std::string body;
    for (std::size_t size : {0u, 1u, 125u, 126u, 127u, 65535u, 65536u, 1000000u}) {
        taketurn::Frames frames;
        const std::string sent(size, 'x');
        std::string in, all = from_server(0x81, sent) + from_server(0x81, "next");
        int got = 0;
        for (std::size_t i = 0; got == 0 && i < all.size(); i += size > 1000 ? 777 : 1) {  // it comes in small pieces
            in += all.substr(i, size > 1000 ? 777 : 1);
            got = frames.next(in, kind, body);
        }
        check("a text of " + std::to_string(size), got == 1 && kind == 1 && body == sent);
        // Our own frame, with its mask taken off again.
        const std::string ours = taketurn::frame_of(1, sent, 0xA1B2C3D4);
        const std::size_t head = ours.size() - size;
        std::string back;
        for (std::size_t i = 0; i < size; i++) back += static_cast<char>(ours[head + i] ^ ours[head - 4 + i % 4]);
        check("our frame of " + std::to_string(size), (ours[1] & 0x80) != 0 && back == sent && head == (size < 126 ? 6u : size < 65536 ? 8u : 14u));
    }
    {
        taketurn::Frames frames;
        std::string in = from_server(0x01, "ab") + from_server(0x89, "p") + from_server(0x00, "cd") + from_server(0x80, "ef") + from_server(0x88, "\x03\xe8");
        check("a ping between two parts", frames.next(in, kind, body) == 1 && kind == 9 && body == "p");
        check("the parts are one", frames.next(in, kind, body) == 1 && kind == 1 && body == "abcdef");
        check("close", frames.next(in, kind, body) == 1 && kind == 8 && in.empty() && frames.next(in, kind, body) == 0);
    }
    const std::string odd[] = {from_server(0x80, "a"), from_server(0x01, "a") + from_server(0x81, "b"), from_server(0xC1, "a"), from_server(0x83, "a"), from_server(0x8B, ""),
                               from_server(0x09, "p"), from_server(0x89, std::string(126, 'p')), std::string("\x81\x81", 2), std::string("\x81\x7F\xFF\xFF\xFF\xFF\xFF\xFF\xFF\xFF", 10),
                               std::string("\x81\x7F\0\0\0\0\0\x10\0\x01", 10), from_server(0x01, std::string(1 << 19, 'x')) + from_server(0x00, std::string((1 << 19) + 1, 'x'))};
    for (std::size_t i = 0; i < std::size(odd); i++) {
        taketurn::Frames frames;
        std::string in = odd[i];
        int got = 0, turns = 0;
        while ((got = frames.next(in, kind, body)) > 0 && turns < 5) turns++;
        check("odd frame " + std::to_string(i), got == -1);
    }
    std::printf("%d passed, %d failed\n", passed, failed);
    return failed != 0;
}
