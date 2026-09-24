// Minimal RFC 6455 WebSocket client (loopback ws:// only, no TLS).
// Header-only, C++17. Windows via WinSock2, POSIX fallback.
#pragma once

#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

#ifdef _WIN32
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <winsock2.h>
#include <ws2tcpip.h>
#pragma comment(lib, "ws2_32.lib")
#else
#include <arpa/inet.h>
#include <netdb.h>
#include <sys/socket.h>
#include <unistd.h>
#endif

namespace mini_ws {

namespace detail {

inline std::string base64_encode(const unsigned char* data, size_t len) {
    static const char* kTbl = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    std::string out;
    out.reserve(((len + 2) / 3) * 4);
    for (size_t i = 0; i < len; i += 3) {
        unsigned int n = (unsigned int)data[i] << 16;
        int rem = (int)(len - i);
        if (rem > 1) n |= (unsigned int)data[i + 1] << 8;
        if (rem > 2) n |= (unsigned int)data[i + 2];
        out.push_back(kTbl[(n >> 18) & 63]);
        out.push_back(kTbl[(n >> 12) & 63]);
        out.push_back(rem > 1 ? kTbl[(n >> 6) & 63] : '=');
        out.push_back(rem > 2 ? kTbl[n & 63] : '=');
    }
    return out;
}

struct ParsedUrl {
    std::string host;
    int port = 80;
    std::string path = "/";
};

inline ParsedUrl parse_ws_url(const std::string& url) {
    const std::string prefix = "ws://";
    if (url.compare(0, prefix.size(), prefix) != 0) throw std::runtime_error("only ws:// supported");
    std::string rest = url.substr(prefix.size());
    std::string hostport;
    std::string path = "/";
    auto slash = rest.find('/');
    if (slash == std::string::npos) {
        hostport = rest;
    } else {
        hostport = rest.substr(0, slash);
        path = rest.substr(slash);
        if (path.empty()) path = "/";
    }
    ParsedUrl p;
    p.path = path;
    auto colon = hostport.rfind(':');
    if (colon == std::string::npos) {
        p.host = hostport;
        p.port = 80;
    } else {
        p.host = hostport.substr(0, colon);
        p.port = std::stoi(hostport.substr(colon + 1));
    }
    return p;
}

}  // namespace detail

class Socket {
  public:
    Socket() : fd_(-1) {}
    ~Socket() { close(); }
    Socket(const Socket&) = delete;
    Socket& operator=(const Socket&) = delete;
    bool valid() const { return fd_ >= 0; }
#ifdef _WIN32
    using Handle = SOCKET;
    Handle raw() const { return fd_; }
#else
    using Handle = int;
    Handle raw() const { return fd_; }
#endif
    void set(Handle h) { fd_ = h; }
    void close() {
        if (fd_ >= 0) {
#ifdef _WIN32
            ::closesocket(fd_);
#else
            ::close(fd_);
#endif
            fd_ = -1;
        }
    }
    Handle release() {
        Handle h = fd_;
        fd_ = -1;
        return h;
    }

  private:
#ifdef _WIN32
    SOCKET fd_;
#else
    int fd_;
#endif
};

struct Frame {
    int opcode = 1;
    bool fin = true;
    std::string payload;
    bool is_close = false;
    int close_code = 1000;
};

class Client {
  public:
    Client() : connected_(false) {
#ifdef _WIN32
        WSADATA wsa;
        if (WSAStartup(MAKEWORD(2, 2), &wsa) != 0) throw std::runtime_error("WSAStartup failed");
        wsa_on_ = true;
#endif
    }
    ~Client() {
        close();
#ifdef _WIN32
        if (wsa_on_) WSACleanup();
#endif
    }

    void connect(const std::string& url) {
        detail::ParsedUrl p = detail::parse_ws_url(url);
        // Resolve + TCP connect.
#ifdef _WIN32
        struct addrinfo hints{};
        hints.ai_family = AF_UNSPEC;
        hints.ai_socktype = SOCK_STREAM;
        struct addrinfo* res = nullptr;
        std::string port = std::to_string(p.port);
        if (getaddrinfo(p.host.c_str(), port.c_str(), &hints, &res) != 0) {
            throw std::runtime_error("resolve failed");
        }
        SOCKET s = INVALID_SOCKET;
        for (struct addrinfo* ai = res; ai; ai = ai->ai_next) {
            s = socket(ai->ai_family, ai->ai_socktype, ai->ai_protocol);
            if (s == INVALID_SOCKET) continue;
            if (::connect(s, ai->ai_addr, (int)ai->ai_addrlen) == 0) break;
            ::closesocket(s);
            s = INVALID_SOCKET;
        }
        freeaddrinfo(res);
        if (s == INVALID_SOCKET) throw std::runtime_error("connection failed");
        sock_.set(s);
#else
        struct addrinfo hints{};
        hints.ai_family = AF_UNSPEC;
        hints.ai_socktype = SOCK_STREAM;
        struct addrinfo* res = nullptr;
        std::string port = std::to_string(p.port);
        if (getaddrinfo(p.host.c_str(), port.c_str(), &hints, &res) != 0) {
            throw std::runtime_error("resolve failed");
        }
        int s = -1;
        for (struct addrinfo* ai = res; ai; ai = ai->ai_next) {
            s = socket(ai->ai_family, ai->ai_socktype, ai->ai_protocol);
            if (s < 0) continue;
            if (::connect(s, ai->ai_addr, ai->ai_addrlen) == 0) break;
            ::close(s);
            s = -1;
        }
        freeaddrinfo(res);
        if (s < 0) throw std::runtime_error("connection failed");
        sock_.set(s);
#endif
        // Handshake.
        std::array<unsigned char, 16> key_bytes{};
        std::random_device rd;
        for (auto& b : key_bytes) b = (unsigned char)(rd() & 0xFF);
        std::string key = detail::base64_encode(key_bytes.data(), key_bytes.size());
        std::string req = "GET " + p.path + " HTTP/1.1\r\nHost: " + p.host + ":" + std::to_string(p.port) +
                          "\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: " + key +
                          "\r\nSec-WebSocket-Version: 13\r\n\r\n";
        send_all(req.data(), req.size());
        std::string resp = recv_http_headers();
        if (resp.find("101") == std::string::npos) throw std::runtime_error("handshake failed");
        connected_ = true;
    }

    bool is_connected() const { return connected_; }

    void send_text(const std::string& msg) {
        send_frame(0x1, msg.data(), msg.size());
    }

    // Blocking recv of one message (accumulates continuation frames).
    // Returns false on clean close / disconnect.
    bool recv_message(std::string& out, bool& got_close) {
        out.clear();
        got_close = false;
        std::string accum;
        while (true) {
            Frame f;
            if (!recv_frame(f)) return false;
            if (f.is_close) {
                got_close = true;
                send_close(1000);
                return false;
            }
            if (f.opcode == 0x1 || f.opcode == 0x0) {
                accum += f.payload;
                if (f.fin) {
                    out = accum;
                    return true;
                }
            } else if (f.opcode == 0x9) {
                send_frame(0xA, f.payload.data(), f.payload.size());
            } else if (f.opcode == 0x8) {
                got_close = true;
                send_close(1000);
                return false;
            }
        }
    }

    void send_close(int code = 1000) {
        unsigned char buf[2];
        buf[0] = (unsigned char)((code >> 8) & 0xFF);
        buf[1] = (unsigned char)(code & 0xFF);
        send_frame(0x8, (const char*)buf, 2);
        connected_ = false;
    }

    void close() {
        if (sock_.valid()) sock_.close();
        connected_ = false;
    }

  private:
    Socket sock_;
    bool connected_;
    std::vector<unsigned char> rxbuf_;
#ifdef _WIN32
    bool wsa_on_ = false;
#endif

    void send_all(const char* data, size_t len) {
        size_t sent = 0;
        while (sent < len) {
#ifdef _WIN32
            int n = ::send(sock_.raw(), data + sent, (int)(len - sent), 0);
#else
            ssize_t n = ::send(sock_.raw(), data + sent, len - sent, 0);
#endif
            if (n <= 0) throw std::runtime_error("send failed");
            sent += (size_t)n;
        }
    }

    void recv_fill(size_t need) {
        while (rxbuf_.size() < need) {
            char tmp[4096];
#ifdef _WIN32
            int n = ::recv(sock_.raw(), tmp, sizeof(tmp), 0);
#else
            ssize_t n = ::recv(sock_.raw(), tmp, sizeof(tmp), 0);
#endif
            if (n <= 0) throw std::runtime_error("recv eof");
            rxbuf_.insert(rxbuf_.end(), tmp, tmp + n);
        }
    }

    std::string recv_http_headers() {
        std::string acc;
        char tmp[1024];
        while (acc.find("\r\n\r\n") == std::string::npos) {
#ifdef _WIN32
            int n = ::recv(sock_.raw(), tmp, sizeof(tmp), 0);
#else
            ssize_t n = ::recv(sock_.raw(), tmp, sizeof(tmp), 0);
#endif
            if (n <= 0) throw std::runtime_error("handshake eof");
            acc.append(tmp, tmp + n);
            if (acc.size() > 65536) throw std::runtime_error("handshake too large");
        }
        return acc;
    }

    void send_frame(int opcode, const char* data, size_t len) {
        std::vector<unsigned char> hdr;
        hdr.push_back((unsigned char)(0x80 | (opcode & 0x0F)));
        std::random_device rd;
        unsigned char mask[4] = {(unsigned char)(rd() & 0xFF), (unsigned char)(rd() & 0xFF),
                                 (unsigned char)(rd() & 0xFF), (unsigned char)(rd() & 0xFF)};
        if (len < 126) {
            hdr.push_back((unsigned char)(0x80 | len));
        } else if (len < 65536) {
            hdr.push_back((unsigned char)(0x80 | 126));
            hdr.push_back((unsigned char)((len >> 8) & 0xFF));
            hdr.push_back((unsigned char)(len & 0xFF));
        } else {
            hdr.push_back((unsigned char)(0x80 | 127));
            for (int i = 7; i >= 0; --i) hdr.push_back((unsigned char)((len >> (8 * i)) & 0xFF));
        }
        hdr.insert(hdr.end(), mask, mask + 4);
        send_all((const char*)hdr.data(), hdr.size());
        // Masked payload in chunks.
        std::vector<char> chunk(4096);
        size_t off = 0;
        while (off < len) {
            size_t n = len - off;
            if (n > chunk.size()) n = chunk.size();
            for (size_t i = 0; i < n; ++i) chunk[i] = data[off + i] ^ mask[(off + i) % 4];
            send_all(chunk.data(), n);
            off += n;
        }
    }

    bool recv_frame(Frame& f) {
        try {
            recv_fill(2);
        } catch (...) {
            return false;
        }
        unsigned char b0 = rxbuf_[0], b1 = rxbuf_[1];
        rxbuf_.erase(rxbuf_.begin(), rxbuf_.begin() + 2);
        bool fin = (b0 & 0x80) != 0;
        int opcode = b0 & 0x0F;
        bool masked = (b1 & 0x80) != 0;
        uint64_t plen = b1 & 0x7F;
        if (plen == 126) {
            recv_fill(2);
            plen = ((uint64_t)rxbuf_[0] << 8) | rxbuf_[1];
            rxbuf_.erase(rxbuf_.begin(), rxbuf_.begin() + 2);
        } else if (plen == 127) {
            recv_fill(8);
            plen = 0;
            for (int i = 0; i < 8; ++i) plen = (plen << 8) | rxbuf_[i];
            rxbuf_.erase(rxbuf_.begin(), rxbuf_.begin() + 8);
        }
        unsigned char mask[4] = {0, 0, 0, 0};
        if (masked) {
            recv_fill(4);
            for (int i = 0; i < 4; ++i) mask[i] = rxbuf_[i];
            rxbuf_.erase(rxbuf_.begin(), rxbuf_.begin() + 4);
        }
        if (plen > 8 * 1024 * 1024) return false;
        recv_fill((size_t)plen);
        std::string payload;
        payload.resize((size_t)plen);
        for (uint64_t i = 0; i < plen; ++i) {
            unsigned char c = rxbuf_[(size_t)i];
            if (masked) c ^= mask[i % 4];
            payload[(size_t)i] = (char)c;
        }
        rxbuf_.erase(rxbuf_.begin(), rxbuf_.begin() + (size_t)plen);
        f.fin = fin;
        f.opcode = opcode;
        f.payload = payload;
        f.is_close = (opcode == 0x8);
        if (f.is_close && payload.size() >= 2) {
            f.close_code = ((unsigned char)payload[0] << 8) | (unsigned char)payload[1];
        }
        return true;
    }
};

}  // namespace mini_ws
