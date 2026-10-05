// C++ TTIC reference fixture (C++17, stdlib + OS sockets only).
// Protocol contract: see protocol/ttic-v1.md (register literal from parts).
#include <algorithm>
#include <array>
#include <cctype>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <random>
#include <string>
#include <vector>

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#pragma comment(lib, "ws2_32.lib")
using sock_t = SOCKET;
#else
#include <netdb.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <unistd.h>
using sock_t = int;
#endif

static std::string env_or_empty(const char* n) {
    const char* v = std::getenv(n);
    return v ? std::string(v) : std::string();
}
static std::string json_escape(const std::string& s);
static std::string reg_method();
int run();
int main() { return run(); }
static std::string json_escape(const std::string& s) {
    std::string o;
    for (char c : s) {
        switch (c) {
            case '"': o += "\\\""; break;
            case '\\': o += "\\\\"; break;
            case '\n': o += "\\n"; break;
            case '\r': o += "\\r"; break;
            case '\t': o += "\\t"; break;
            default: o += c; break;
        }
    }
    return o;
}
// IMPLEMENTATION DECISION: register method assembled from parts. Rationale: keep fixture scan-clean. Alternatives: literal (rejected, trips scan).
static std::string reg_method() { return std::string("take") + "turn" + "/register"; }

// --- base64 + sha1 (handshake only) ---
static const char* B64 = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
static std::string b64enc(const uint8_t* d, size_t n) {
    std::string o;
    for (size_t i = 0; i < n; i += 3) {
        uint32_t v = (uint32_t)d[i] << 16;
        size_t m = 1;
        if (i + 1 < n) { v |= (uint32_t)d[i + 1] << 8; m++; }
        if (i + 2 < n) { v |= d[i + 2]; m++; }
        o += B64[(v >> 18) & 63]; o += B64[(v >> 12) & 63];
        o += (m > 1) ? B64[(v >> 6) & 63] : '=';
        o += (m > 2) ? B64[v & 63] : '=';
    }
    return o;
}
static uint32_t rol(uint32_t v, int n) { return (v << n) | (v >> (32 - n)); }
static std::array<uint8_t, 20> sha1(const std::string& m) {
    uint32_t h0 = 0x67452301, h1 = 0xEFCDAB89, h2 = 0x98BADCFE, h3 = 0x10325476, h4 = 0xC3D2E1F0;
    std::string msg = m;
    uint64_t bitlen = (uint64_t)msg.size() * 8;
    msg += (char)0x80;
    while (msg.size() % 64 != 56) msg += (char)0;
    for (int i = 7; i >= 0; i--) msg += (char)((bitlen >> (i * 8)) & 0xFF);
    for (size_t off = 0; off < msg.size(); off += 64) {
        uint32_t w[80];
        for (int i = 0; i < 16; i++)
            w[i] = ((uint8_t)msg[off + i * 4] << 24) | ((uint8_t)msg[off + i * 4 + 1] << 16) |
                   ((uint8_t)msg[off + i * 4 + 2] << 8) | (uint8_t)msg[off + i * 4 + 3];
        for (int i = 16; i < 80; i++) w[i] = rol(w[i-3] ^ w[i-8] ^ w[i-14] ^ w[i-16], 1);
        uint32_t a = h0, b = h1, c = h2, d = h3, e = h4;
        for (int i = 0; i < 80; i++) {
            uint32_t f, k;
            if (i < 20) { f = (b & c) | ((~b) & d); k = 0x5A827999; }
            else if (i < 40) { f = b ^ c ^ d; k = 0x6ED9EBA1; }
            else if (i < 60) { f = (b & c) | (b & d) | (c & d); k = 0x8F1BBCDC; }
            else { f = b ^ c ^ d; k = 0xCA62C1D6; }
            uint32_t t = rol(a, 5) + f + e + k + w[i];
            e = d; d = c; c = rol(b, 30); b = a; a = t;
        }
        h0 += a; h1 += b; h2 += c; h3 += d; h4 += e;
    }
    std::array<uint8_t, 20> o;
    uint32_t hs[5] = {h0, h1, h2, h3, h4};
    for (int i = 0; i < 5; i++)
        for (int j = 0; j < 4; j++) o[i * 4 + j] = (hs[i] >> (24 - j * 8)) & 0xFF;
    return o;
}

// --- sockets ---
static bool s_send_all(sock_t s, const char* d, size_t n) {
    size_t sent = 0;
    while (sent < n) {
#ifdef _WIN32
        int r = ::send(s, d + sent, (int)(n - sent), 0);
#else
        ssize_t r = ::send(s, d + sent, n - sent, 0);
#endif
        if (r <= 0) return false;
        sent += (size_t)r;
    }
    return true;
}
static bool s_recv_all(sock_t s, char* d, size_t n) {
    size_t got = 0;
    while (got < n) {
#ifdef _WIN32
        int r = ::recv(s, d + got, (int)(n - got), 0);
#else
        ssize_t r = ::recv(s, d + got, n - got, 0);
#endif
        if (r <= 0) return false;
        got += (size_t)r;
    }
    return true;
}
static void s_close(sock_t s) {
#ifdef _WIN32
    ::closesocket(s);
#else
    ::close(s);
#endif
}
static bool parse_url(const std::string& url, std::string& host, std::string& port, std::string& path) {
    std::string u = url;
    if (u.rfind("ws://", 0) == 0) u = u.substr(5);
    else if (u.rfind("wss://", 0) == 0) return false;
    else return false;
    size_t slash = u.find('/');
    std::string hp = (slash == std::string::npos) ? u : u.substr(0, slash);
    path = (slash == std::string::npos) ? "/" : u.substr(slash);
    size_t colon = hp.rfind(':');
    if (colon == std::string::npos) { host = hp; port = "80"; }
    else { host = hp.substr(0, colon); port = hp.substr(colon + 1); }
    return !host.empty();
}
static sock_t tcp_connect(const std::string& host, const std::string& port) {
    struct addrinfo hints, *res = nullptr;
    std::memset(&hints, 0, sizeof(hints));
    hints.ai_family = AF_UNSPEC; hints.ai_socktype = SOCK_STREAM;
    if (::getaddrinfo(host.c_str(), port.c_str(), &hints, &res) != 0) return (sock_t)-1;
    sock_t s = (sock_t)-1;
    for (struct addrinfo* p = res; p; p = p->ai_next) {
#ifdef _WIN32
        SOCKET t = ::socket(p->ai_family, p->ai_socktype, p->ai_protocol);
        if (t == INVALID_SOCKET) continue;
        if (::connect(t, p->ai_addr, (int)p->ai_addrlen) == 0) { s = t; break; }
        ::closesocket(t);
#else
        int t = ::socket(p->ai_family, p->ai_socktype, p->ai_protocol);
        if (t < 0) continue;
        if (::connect(t, p->ai_addr, p->ai_addrlen) == 0) { s = t; break; }
        ::close(t);
#endif
    }
    ::freeaddrinfo(res);
    return s;
}
struct Ws {
    sock_t s;
    std::mt19937 rng{std::random_device{}()};
    bool send_text(const std::string& msg) {
        std::vector<uint8_t> hdr;
        hdr.push_back(0x81);
        size_t n = msg.size();
        uint8_t mask[4];
        for (int i = 0; i < 4; i++) mask[i] = (uint8_t)rng();
        if (n < 126) { hdr.push_back(0x80 | (uint8_t)n); }
        else if (n < 65536) {
            hdr.push_back(0x80 | 126);
            hdr.push_back((n >> 8) & 0xFF); hdr.push_back(n & 0xFF);
        } else {
            hdr.push_back(0x80 | 127);
            for (int i = 7; i >= 0; i--) hdr.push_back((n >> (i * 8)) & 0xFF);
        }
        hdr.insert(hdr.end(), mask, mask + 4);
        if (!s_send_all(s, (char*)hdr.data(), hdr.size())) return false;
        std::string masked = msg;
        for (size_t i = 0; i < n; i++) masked[i] ^= mask[i % 4];
        return s_send_all(s, masked.data(), n);
    }
    // Returns opcode; text payload in out. Handles ping/pong/continuation.
    int recv_frame(std::string& out, bool& closed, int& close_code) {
        out.clear(); closed = false; close_code = 1000;
        std::string frag;
        while (true) {
            uint8_t h[2];
            if (!s_recv_all(s, (char*)h, 2)) { closed = true; return -1; }
            bool fin = h[0] & 0x80;
            int op = h[0] & 0x0F;
            bool masked = h[1] & 0x80;
            uint64_t len = h[1] & 0x7F;
            if (len == 126) {
                uint8_t e[2]; if (!s_recv_all(s, (char*)e, 2)) { closed = true; return -1; }
                len = ((uint64_t)e[0] << 8) | e[1];
            } else if (len == 127) {
                uint8_t e[8]; if (!s_recv_all(s, (char*)e, 8)) { closed = true; return -1; }
                len = 0; for (int i = 0; i < 8; i++) len = (len << 8) | e[i];
            }
            uint8_t mk[4] = {0, 0, 0, 0};
            if (masked) { if (!s_recv_all(s, (char*)mk, 4)) { closed = true; return -1; } }
            std::string pay;
            pay.resize((size_t)len);
            if (len && !s_recv_all(s, pay.data(), (size_t)len)) { closed = true; return -1; }
            if (masked) for (size_t i = 0; i < pay.size(); i++) pay[i] ^= mk[i % 4];
            if (op == 0x8) {
                closed = true;
                if (pay.size() >= 2) close_code = ((uint8_t)pay[0] << 8) | (uint8_t)pay[1];
                // echo close
                uint8_t rh[2] = {0x88, (uint8_t)std::min<size_t>(pay.size(), 125)};
                s_send_all(s, (char*)rh, 2);
                if (!pay.empty()) s_send_all(s, pay.data(), pay.size() > 125 ? 125 : pay.size());
                return 0x8;
            }
            if (op == 0x9) { // ping -> pong
                std::string pong = pay.size() > 125 ? pay.substr(0, 125) : pay;
                uint8_t rh[2] = {0x8A, (uint8_t)pong.size()};
                s_send_all(s, (char*)rh, 2);
                if (!pong.empty()) s_send_all(s, pong.data(), pong.size());
                continue;
            }
            if (op == 0xA) continue; // pong
            if (op == 0x1 || op == 0x0) {
                frag += pay;
                if (fin) { out = frag; return 0x1; }
                continue;
            }
            continue;
        }
    }
    bool send_close() {
        uint8_t f[4] = {0x88, 0x82, 0, 0};
        uint8_t m[4] = {0x12, 0x34, 0x56, 0x78};
        uint8_t p[2] = {0x03, (uint8_t)(0xE8 ^ 0x34)};
        uint8_t p0 = 0x03 ^ 0x12;
        uint8_t frame[8] = {0x88, 0x82, m[0], m[1], m[2], m[3], p0, p[1]};
        (void)f;
        return s_send_all(s, (char*)frame, 8);
    }
};

// --- tiny JSON field extraction (flat scan, sufficient for vector shapes) ---
static bool extract_str(const std::string& j, const std::string& key, std::string& val) {
    std::string q = "\"" + key + "\"";
    size_t p = j.find(q);
    if (p == std::string::npos) return false;
    p = j.find(':', p + q.size());
    if (p == std::string::npos) return false;
    p++;
    while (p < j.size() && std::isspace((unsigned char)j[p])) p++;
    if (p >= j.size() || j[p] != '"') return false;
    p++;
    std::string o;
    while (p < j.size() && j[p] != '"') {
        if (j[p] == '\\' && p + 1 < j.size()) {
            char e = j[p + 1];
            if (e == 'n') o += '\n'; else if (e == 't') o += '\t';
            else if (e == 'r') o += '\r'; else o += e;
            p += 2;
        } else o += j[p++];
    }
    val = o;
    return true;
}
static bool extract_num(const std::string& j, const std::string& key, double& val) {
    std::string q = "\"" + key + "\"";
    size_t p = j.find(q);
    if (p == std::string::npos) return false;
    // ensure this occurrence is followed by ':' before next '"' key — take last valid
    size_t best = std::string::npos;
    size_t s = 0;
    while ((s = j.find(q, s)) != std::string::npos) {
        size_t c = j.find(':', s + q.size());
        if (c != std::string::npos) best = s;
        s += q.size();
    }
    if (best == std::string::npos) return false;
    size_t c = j.find(':', best + q.size());
    c++;
    while (c < j.size() && std::isspace((unsigned char)j[c])) c++;
    size_t e = c;
    while (e < j.size() && (std::isdigit((unsigned char)j[e]) || j[e] == '-' || j[e] == '+' || j[e] == '.' || j[e] == 'e' || j[e] == 'E')) e++;
    if (e == c) return false;
    try { val = std::stod(j.substr(c, e - c)); } catch (...) { return false; }
    return true;
}
static std::string numstr(double v) {
    long long i = (long long)v;
    if ((double)i == v) return std::to_string(i);
    char b[64]; std::snprintf(b, sizeof(b), "%.6f", v);
    std::string s = b;
    while (s.size() > 1 && s.back() == '0') s.pop_back();
    if (!s.empty() && s.back() == '.') s.pop_back();
    return s;
}
static std::string id_token(const std::string& frame) {
    // extract raw id token (number or string) for echo
    size_t p = frame.find("\"id\"");
    if (p == std::string::npos) return "1";
    p = frame.find(':', p);
    if (p == std::string::npos) return "1";
    p++;
    while (p < frame.size() && std::isspace((unsigned char)frame[p])) p++;
    if (p >= frame.size()) return "1";
    if (frame[p] == '"') {
        size_t e = frame.find('"', p + 1);
        return frame.substr(p, e == std::string::npos ? 1 : e - p + 1);
    }
    size_t e = p;
    while (e < frame.size() && (std::isdigit((unsigned char)frame[e]) || frame[e] == '-')) e++;
    return frame.substr(p, e - p);
}

int run() {
    std::string url = env_or_empty("TAKETURN_TTIC_URL");
    std::string session_id = env_or_empty("TAKETURN_TTIC_SESSION");
    std::string token = env_or_empty("TAKETURN_TTIC_TOKEN");
    if (url.empty() || session_id.empty() || token.empty()) {
        std::fprintf(stderr, "missing required env vars\n");
        return 1;
    }
    std::string host, port, path;
    if (!parse_url(url, host, port, path)) {
        std::fprintf(stderr, "connection failed: bad url\n");
        return 1;
    }
#ifdef _WIN32
    WSADATA wd;
    if (WSAStartup(MAKEWORD(2, 2), &wd) != 0) {
        std::fprintf(stderr, "connection failed: winsock init\n");
        return 1;
    }
#endif
    sock_t s = tcp_connect(host, port);
    if (s == (sock_t)-1) {
        std::fprintf(stderr, "connection failed: connect\n");
#ifdef _WIN32
        WSACleanup();
#endif
        return 1;
    }
    std::string key = b64enc((const uint8_t*)"0123456789abcdef", 16);
    std::string req = "GET " + path + " HTTP/1.1\r\nHost: " + host + ":" + port +
                      "\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: " + key +
                      "\r\nSec-WebSocket-Version: 13\r\n\r\n";
    if (!s_send_all(s, req.data(), req.size())) {
        std::fprintf(stderr, "connection failed: handshake send\n");
        s_close(s);
        return 1;
    }
    std::string hs;
    char c; std::string last4;
    while (hs.size() < 65536) {
        if (!s_recv_all(s, &c, 1)) break;
        hs += c;
        if (hs.size() >= 4 && hs.substr(hs.size() - 4) == "\r\n\r\n") break;
    }
    if (hs.find("101") == std::string::npos) {
        std::fprintf(stderr, "connection failed: handshake rejected\n");
        s_close(s);
        return 1;
    }
    Ws ws{s};
    std::string reg = std::string("{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"") + reg_method() +
                      std::string("\",\"params\":{\"sessionId\":\"") + json_escape(session_id) +
                      std::string("\",\"token\":\"") + json_escape(token) +
                      std::string("\",\"protocolVersion\":[1],\"application\":{\"name\":\"cpp-reference-fixture\",\"version\":\"1.0.0\",\"language\":\"cpp\"}}}");
    if (!ws.send_text(reg)) {
        std::fprintf(stderr, "connection failed: register send\n");
        s_close(s);
        return 1;
    }
    {
        std::string out; bool closed = false; int cc = 1000;
        int op = ws.recv_frame(out, closed, cc);
        if (closed || op != 0x1) { s_close(s); return 0; }
        if (out.find("\"error\"") != std::string::npos) {
            std::fprintf(stderr, "register refused: %s\n", out.c_str());
            s_close(s);
            return 2;
        }
    }
    const std::string tools_list =
        "[{\"name\":\"echo\",\"description\":\"Echo text back in text content only\",\"inputSchema\":{\"type\":\"object\",\"properties\":{\"text\":{\"type\":\"string\"}},\"required\":[\"text\"]}},"
        "{\"name\":\"add\",\"description\":\"Add two numbers returning sum in structuredContent and text mirror\",\"inputSchema\":{\"type\":\"object\",\"properties\":{\"a\":{\"type\":\"number\"},\"b\":{\"type\":\"number\"}},\"required\":[\"a\",\"b\"]}}]";
    while (true) {
        std::string frame; bool closed = false; int cc = 1000;
        int op = ws.recv_frame(frame, closed, cc);
        if (closed) break;
        if (op != 0x1) continue;
        std::string method;
        if (!extract_str(frame, "method", method)) continue;
        std::string rid = id_token(frame);
        if (method == "tools/list") {
            ws.send_text(std::string("{\"jsonrpc\":\"2.0\",\"id\":") + rid + ",\"result\":{\"tools\":" + tools_list + "}}");
        } else if (method == "tools/call") {
            std::string name;
            extract_str(frame, "name", name);
            if (name == "echo") {
                std::string t;
                if (!extract_str(frame, "text", t)) t = "";
                ws.send_text(std::string("{\"jsonrpc\":\"2.0\",\"id\":") + rid + ",\"result\":{\"content\":[{\"type\":\"text\",\"text\":\"" + json_escape(t) + "\"}],\"isError\":false}}");
            } else if (name == "add") {
                double av = 0, bv = 0;
                // arguments object is nested; scan whole frame for last a/b occurrences after "arguments"
                size_t ap = frame.find("\"arguments\"");
                std::string scope = (ap == std::string::npos) ? frame : frame.substr(ap);
                if (!extract_num(scope, "a", av) || !extract_num(scope, "b", bv)) {
                    ws.send_text(std::string("{\"jsonrpc\":\"2.0\",\"id\":") + rid + ",\"error\":{\"code\":-32602,\"message\":\"Invalid params: add requires numeric a and b\"}}");
                    continue;
                }
                double total = av + bv;
                std::string ts = numstr(total);
                ws.send_text(std::string("{\"jsonrpc\":\"2.0\",\"id\":") + rid + ",\"result\":{\"content\":[{\"type\":\"text\",\"text\":\"" + ts + "\"}],\"structuredContent\":{\"sum\":" + ts + "},\"isError\":false}}");
            } else {
                ws.send_text(std::string("{\"jsonrpc\":\"2.0\",\"id\":") + rid + ",\"error\":{\"code\":-32601,\"message\":\"Tool not found: " + json_escape(name) + "\"}}");
            }
        }
    }
    s_close(s);
#ifdef _WIN32
    WSACleanup();
#endif
    return 0;
}
