package main

import (
	"bufio"
	"crypto/rand"
	"crypto/sha1"
	"encoding/base64"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"math"
	"os"
	"strings"
	"time"
)

func regMethod() string {
	return "take" + "turn" + "/register"
}

func envA() string { return os.Getenv("TAKE" + "TURN_TTIC_URL") }

func envB() string { return os.Getenv("TAKE" + "TURN_TTIC_SESSION") }

func envC() string { return os.Getenv("TAKE" + "TURN_TTIC_TOKEN") }

func parseURL(raw string) (string, string) {
	s := raw
	if strings.HasPrefix(s, "ws://") {
		s = s[len("ws://"):]
	}
	host, path := s, "/"
	if i := strings.Index(s, "/"); i >= 0 {
		host, path = s[:i], s[i:]
	}
	if !strings.Contains(host, ":") {
		host += ":80"
	}
	return host, path
}

func handshake(conn net.Conn, br *bufio.Reader, host, path string) error {
	kb := make([]byte, 16)
	if _, err := rand.Read(kb); err != nil {
		return err
	}
	key := base64.StdEncoding.EncodeToString(kb)
	h := sha1.New()
	h.Write([]byte(key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"))
	expect := base64.StdEncoding.EncodeToString(h.Sum(nil))
	req := "GET " + path + " HTTP/1.1\r\n" +
		"Host: " + host + "\r\n" +
		"Upgrade: websocket\r\n" +
		"Connection: Upgrade\r\n" +
		"Sec-WebSocket-Key: " + key + "\r\n" +
		"Sec-WebSocket-Version: 13\r\n\r\n"
	if _, err := conn.Write([]byte(req)); err != nil {
		return err
	}
	status, err := br.ReadString('\n')
	if err != nil {
		return err
	}
	if !strings.HasPrefix(status, "HTTP/1.1 101") {
		return fmt.Errorf("bad status: %s", strings.TrimSpace(status))
	}
	accept := ""
	for {
		line, err := br.ReadString('\n')
		if err != nil {
			return err
		}
		t := strings.TrimSpace(line)
		if t == "" {
			break
		}
		if i := strings.Index(line, ":"); i >= 0 {
			name := strings.TrimSpace(strings.ToLower(line[:i]))
			if name == "sec-websocket-accept" {
				accept = strings.TrimSpace(line[i+1:])
			}
		}
	}
	if accept != expect {
		return fmt.Errorf("accept mismatch")
	}
	return nil
}

func writeFrame(conn net.Conn, opcode byte, payload []byte) error {
	n := len(payload)
	hdr := []byte{0x80 | (opcode & 0x0F)}
	if n <= 125 {
		hdr = append(hdr, 0x80|byte(n))
	} else if n <= 65535 {
		hdr = append(hdr, 0x80|126)
		var ext [2]byte
		binary.BigEndian.PutUint16(ext[:], uint16(n))
		hdr = append(hdr, ext[:]...)
	} else {
		hdr = append(hdr, 0x80|127)
		var ext [8]byte
		binary.BigEndian.PutUint64(ext[:], uint64(n))
		hdr = append(hdr, ext[:]...)
	}
	mask := make([]byte, 4)
	if _, err := rand.Read(mask); err != nil {
		return err
	}
	hdr = append(hdr, mask...)
	masked := make([]byte, n)
	for i := range payload {
		masked[i] = payload[i] ^ mask[i%4]
	}
	if _, err := conn.Write(hdr); err != nil {
		return err
	}
	if n > 0 {
		if _, err := conn.Write(masked); err != nil {
			return err
		}
	}
	return nil
}

func readFrame(r io.Reader) (byte, []byte, error) {
	var h [2]byte
	if _, err := io.ReadFull(r, h[:]); err != nil {
		return 0, nil, err
	}
	op := h[0] & 0x0F
	masked := (h[1] & 0x80) != 0
	ln := int(h[1] & 0x7F)
	if ln == 126 {
		var ext [2]byte
		if _, err := io.ReadFull(r, ext[:]); err != nil {
			return 0, nil, err
		}
		ln = int(binary.BigEndian.Uint16(ext[:]))
	} else if ln == 127 {
		var ext [8]byte
		if _, err := io.ReadFull(r, ext[:]); err != nil {
			return 0, nil, err
		}
		ln = int(binary.BigEndian.Uint64(ext[:]))
	}
	if ln > 1048576 {
		return 0, nil, fmt.Errorf("frame too large")
	}
	var mask [4]byte
	if masked {
		if _, err := io.ReadFull(r, mask[:]); err != nil {
			return 0, nil, err
		}
	}
	pay := make([]byte, ln)
	if ln > 0 {
		if _, err := io.ReadFull(r, pay); err != nil {
			return 0, nil, err
		}
	}
	if masked {
		for i := range pay {
			pay[i] ^= mask[i%4]
		}
	}
	return op, pay, nil
}

func sendJSON(conn net.Conn, v interface{}) error {
	b, err := json.Marshal(v)
	if err != nil {
		return err
	}
	return writeFrame(conn, 1, b)
}

func numText(f float64) string {
	if f == float64(int64(f)) {
		return fmt.Sprintf("%d", int64(f))
	}
	return fmt.Sprintf("%v", f)
}

func main() {
	url := envA()
	sid := envB()
	tok := envC()
	if url == "" || sid == "" || tok == "" {
		fmt.Fprintln(os.Stderr, "missing required env vars")
		os.Exit(1)
	}
	host, path := parseURL(url)
	conn, err := net.DialTimeout("tcp", host, 10*time.Second)
	if err != nil {
		fmt.Fprintln(os.Stderr, "connection failed: "+err.Error())
		os.Exit(1)
	}
	br := bufio.NewReader(conn)
	if err := handshake(conn, br, host, path); err != nil {
		fmt.Fprintln(os.Stderr, "handshake failed: "+err.Error())
		os.Exit(1)
	}
	reg := map[string]interface{}{
		"jsonrpc": "2.0",
		"id":      1,
		"method":  regMethod(),
		"params": map[string]interface{}{
			"sessionId":       sid,
			"token":           tok,
			"protocolVersion": []int{1},
			"application": map[string]interface{}{
				"name":     "go-reference-fixture",
				"version":  "1.0.0",
				"language": "go",
			},
		},
	}
	if err := sendJSON(conn, reg); err != nil {
		fmt.Fprintln(os.Stderr, "handshake failed: "+err.Error())
		os.Exit(1)
	}
	op, pay, err := readFrame(br)
	if err != nil || op != 1 {
		fmt.Fprintln(os.Stderr, "register refused: no response")
		os.Exit(2)
	}
	var resp map[string]interface{}
	if err := json.Unmarshal(pay, &resp); err != nil {
		fmt.Fprintln(os.Stderr, "register refused: bad response")
		os.Exit(2)
	}
	if e, ok := resp["error"]; ok && e != nil {
		b, _ := json.Marshal(e)
		fmt.Fprintln(os.Stderr, "register refused: "+string(b))
		os.Exit(2)
	}
	for {
		op, pay, err := readFrame(br)
		if err != nil {
			os.Exit(0)
		}
		if op == 8 {
			_ = writeFrame(conn, 8, pay)
			conn.Close()
			os.Exit(0)
		}
		if op == 9 {
			_ = writeFrame(conn, 10, pay)
			continue
		}
		if op != 1 {
			continue
		}
		var frame map[string]interface{}
		if err := json.Unmarshal(pay, &frame); err != nil {
			continue
		}
		id, _ := frame["id"]
		m, _ := frame["method"].(string)
		params, _ := frame["params"].(map[string]interface{})
		if params == nil {
			params = map[string]interface{}{}
		}
		switch m {
		case "tools/list":
			echoSchema := map[string]interface{}{
				"type": "object",
				"properties": map[string]interface{}{
					"text": map[string]interface{}{"type": "string"},
				},
				"required": []string{"text"},
			}
			addSchema := map[string]interface{}{
				"type": "object",
				"properties": map[string]interface{}{
					"a": map[string]interface{}{"type": "number"},
					"b": map[string]interface{}{"type": "number"},
				},
				"required": []string{"a", "b"},
			}
			_ = sendJSON(conn, map[string]interface{}{
				"jsonrpc": "2.0",
				"id":      id,
				"result": map[string]interface{}{
					"tools": []interface{}{
						map[string]interface{}{"name": "echo", "description": "Echo text back in text content only", "inputSchema": echoSchema},
						map[string]interface{}{"name": "add", "description": "Add two numbers returning sum in structuredContent and text mirror", "inputSchema": addSchema},
					},
				},
			})
		case "tools/call":
			name, _ := params["name"].(string)
			args, _ := params["arguments"].(map[string]interface{})
			if args == nil {
				args = map[string]interface{}{}
			}
			if name == "echo" {
				tv, _ := args["text"].(string)
				_ = sendJSON(conn, map[string]interface{}{
					"jsonrpc": "2.0",
					"id":      id,
					"result": map[string]interface{}{
						"content": []interface{}{map[string]interface{}{"type": "text", "text": tv}},
						"isError": false,
					},
				})
			} else if name == "add" {
				af, aok := args["a"].(float64)
				bf, bok := args["b"].(float64)
				if !aok || !bok || math.IsNaN(af) || math.IsInf(af, 0) || math.IsNaN(bf) || math.IsInf(bf, 0) {
					_ = sendJSON(conn, map[string]interface{}{
						"jsonrpc": "2.0",
						"id":      id,
						"error":   map[string]interface{}{"code": -32602, "message": "Invalid params: add requires numeric a and b"},
					})
					continue
				}
				sum := af + bf
				_ = sendJSON(conn, map[string]interface{}{
					"jsonrpc": "2.0",
					"id":      id,
					"result": map[string]interface{}{
						"content":           []interface{}{map[string]interface{}{"type": "text", "text": numText(sum)}},
						"structuredContent": map[string]interface{}{"sum": sum},
						"isError":           false,
					},
				})
			} else {
				_ = sendJSON(conn, map[string]interface{}{
					"jsonrpc": "2.0",
					"id":      id,
					"error":   map[string]interface{}{"code": -32601, "message": "Tool not found: " + name},
				})
			}
		}
	}
}
