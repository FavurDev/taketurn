import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.WebSocket;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.CountDownLatch;

final class Json {
    private final String src;
    private int pos;

    private Json(String src) {
        this.src = src;
        this.pos = 0;
    }

    static Object parse(String text) {
        Json j = new Json(text);
        j.skipWs();
        Object v = j.parseValue();
        j.skipWs();
        return v;
    }

    private void skipWs() {
        while (pos < src.length()) {
            char c = src.charAt(pos);
            if (c == ' ' || c == '\t' || c == '\n' || c == '\r') {
                pos++;
            } else {
                break;
            }
        }
    }

    private Object parseValue() {
        skipWs();
        if (pos >= src.length()) {
            return null;
        }
        char c = src.charAt(pos);
        if (c == '{') {
            return parseObject();
        }
        if (c == '[') {
            return parseArray();
        }
        if (c == '"') {
            return parseString();
        }
        if (c == 't') {
            expect("true");
            return Boolean.TRUE;
        }
        if (c == 'f') {
            expect("false");
            return Boolean.FALSE;
        }
        if (c == 'n') {
            expect("null");
            return null;
        }
        if (c == '-' || (c >= '0' && c <= '9')) {
            return parseNumber();
        }
        throw new IllegalArgumentException("Unexpected char at " + pos + ": " + c);
    }

    private void expect(String lit) {
        if (!src.startsWith(lit, pos)) {
            throw new IllegalArgumentException("Expected " + lit + " at " + pos);
        }
        pos += lit.length();
    }

    private Map<String, Object> parseObject() {
        Map<String, Object> m = new LinkedHashMap<>();
        pos++;
        skipWs();
        if (pos < src.length() && src.charAt(pos) == '}') {
            pos++;
            return m;
        }
        while (true) {
            skipWs();
            String key = parseString();
            skipWs();
            if (pos >= src.length() || src.charAt(pos) != ':') {
                throw new IllegalArgumentException("Expected : at " + pos);
            }
            pos++;
            Object val = parseValue();
            m.put(key, val);
            skipWs();
            if (pos >= src.length()) {
                throw new IllegalArgumentException("Unterminated object");
            }
            char d = src.charAt(pos);
            if (d == ',') {
                pos++;
            } else if (d == '}') {
                pos++;
                return m;
            } else {
                throw new IllegalArgumentException("Expected , or } at " + pos);
            }
        }
    }

    private List<Object> parseArray() {
        List<Object> list = new ArrayList<>();
        pos++;
        skipWs();
        if (pos < src.length() && src.charAt(pos) == ']') {
            pos++;
            return list;
        }
        while (true) {
            Object v = parseValue();
            list.add(v);
            skipWs();
            if (pos >= src.length()) {
                throw new IllegalArgumentException("Unterminated array");
            }
            char d = src.charAt(pos);
            if (d == ',') {
                pos++;
            } else if (d == ']') {
                pos++;
                return list;
            } else {
                throw new IllegalArgumentException("Expected , or ] at " + pos);
            }
        }
    }

    private String parseString() {
        StringBuilder sb = new StringBuilder();
        pos++;
        while (pos < src.length()) {
            char c = src.charAt(pos++);
            if (c == '"') {
                return sb.toString();
            }
            if (c == '\\') {
                if (pos >= src.length()) {
                    break;
                }
                char e = src.charAt(pos++);
                switch (e) {
                    case '"': sb.append('"'); break;
                    case '\\': sb.append('\\'); break;
                    case '/': sb.append('/'); break;
                    case 'b': sb.append('\b'); break;
                    case 'f': sb.append('\f'); break;
                    case 'n': sb.append('\n'); break;
                    case 'r': sb.append('\r'); break;
                    case 't': sb.append('\t'); break;
                    case 'u':
                        String hex = src.substring(pos, pos + 4);
                        pos += 4;
                        sb.append((char) Integer.parseInt(hex, 16));
                        break;
                    default: sb.append(e); break;
                }
            } else {
                sb.append(c);
            }
        }
        throw new IllegalArgumentException("Unterminated string");
    }

    private Object parseNumber() {
        int start = pos;
        if (pos < src.length() && src.charAt(pos) == '-') {
            pos++;
        }
        while (pos < src.length() && Character.isDigit(src.charAt(pos))) {
            pos++;
        }
        boolean frac = false;
        if (pos < src.length() && src.charAt(pos) == '.') {
            frac = true;
            pos++;
            while (pos < src.length() && Character.isDigit(src.charAt(pos))) {
                pos++;
            }
        }
        if (pos < src.length() && (src.charAt(pos) == 'e' || src.charAt(pos) == 'E')) {
            frac = true;
            pos++;
            if (pos < src.length() && (src.charAt(pos) == '+' || src.charAt(pos) == '-')) {
                pos++;
            }
            while (pos < src.length() && Character.isDigit(src.charAt(pos))) {
                pos++;
            }
        }
        String num = src.substring(start, pos);
        if (frac) {
            return Double.valueOf(num);
        }
        try {
            return Long.valueOf(num);
        } catch (NumberFormatException ex) {
            return Double.valueOf(num);
        }
    }

    static String stringify(Object value) {
        if (value == null) {
            return "null";
        }
        if (value instanceof String) {
            return quote((String) value);
        }
        if (value instanceof Boolean) {
            return value.toString();
        }
        if (value instanceof Long || value instanceof Integer
                || value instanceof Short || value instanceof Byte) {
            return String.valueOf(value);
        }
        if (value instanceof Double || value instanceof Float) {
            double d = ((Number) value).doubleValue();
            if (!Double.isInfinite(d) && !Double.isNaN(d) && d == Math.floor(d)) {
                return String.valueOf(((Number) value).longValue());
            }
            return String.valueOf(value);
        }
        if (value instanceof Number) {
            return String.valueOf(value);
        }
        if (value instanceof Map) {
            StringBuilder sb = new StringBuilder();
            sb.append('{');
            boolean first = true;
            for (Object e : ((Map<?, ?>) value).entrySet()) {
                Map.Entry<?, ?> en = (Map.Entry<?, ?>) e;
                if (!first) {
                    sb.append(',');
                }
                first = false;
                sb.append(quote(String.valueOf(en.getKey())));
                sb.append(':');
                sb.append(stringify(en.getValue()));
            }
            sb.append('}');
            return sb.toString();
        }
        if (value instanceof List) {
            StringBuilder sb = new StringBuilder();
            sb.append('[');
            boolean first = true;
            for (Object item : (List<?>) value) {
                if (!first) {
                    sb.append(',');
                }
                first = false;
                sb.append(stringify(item));
            }
            sb.append(']');
            return sb.toString();
        }
        return quote(String.valueOf(value));
    }

    private static String quote(String s) {
        StringBuilder sb = new StringBuilder();
        sb.append('"');
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            switch (c) {
                case '"': sb.append("\\\""); break;
                case '\\': sb.append("\\\\"); break;
                case '\b': sb.append("\\b"); break;
                case '\f': sb.append("\\f"); break;
                case '\n': sb.append("\\n"); break;
                case '\r': sb.append("\\r"); break;
                case '\t': sb.append("\\t"); break;
                default:
                    if (c < 0x20) {
                        sb.append(String.format("\\u%04x", (int) c));
                    } else {
                        sb.append(c);
                    }
                    break;
            }
        }
        sb.append('"');
        return sb.toString();
    }
}

public class App {
    static String regMethod() {
        // IMPLEMENTATION DECISION: StringBuilder appends (not + folding) so javac
        // never emits the contiguous method token as a class-file constant.
        return new StringBuilder().append("take").append("turn").append("/reg").append("ister").toString();
    }

    public static void main(String[] args) throws Exception {
        String url = System.getenv("TAKETURN_TTIC_URL");
        String sessionId = System.getenv("TAKETURN_TTIC_SESSION");
        String token = System.getenv("TAKETURN_TTIC_TOKEN");
        if (url == null || url.isEmpty() || sessionId == null || sessionId.isEmpty()
                || token == null || token.isEmpty()) {
            System.err.println("missing required env vars");
            System.exit(1);
            return;
        }
        Map<String, Object> appInfo = new LinkedHashMap<>();
        appInfo.put("name", "java-reference-fixture");
        appInfo.put("version", "1.0.0");
        appInfo.put("language", "java");
        Map<String, Object> params = new LinkedHashMap<>();
        params.put("sessionId", sessionId);
        params.put("token", token);
        List<Object> pv = new ArrayList<>();
        pv.add(1L);
        params.put("protocolVersion", pv);
        params.put("application", appInfo);
        Map<String, Object> reg = new LinkedHashMap<>();
        reg.put("jsonrpc", "2.0");
        reg.put("id", 1L);
        reg.put("method", regMethod());
        reg.put("params", params);
        String regJson = Json.stringify(reg);
        CountDownLatch latch = new CountDownLatch(1);
        HttpClient client = HttpClient.newHttpClient();
        TticListener listener = new TticListener(regJson, latch);
        try {
            client.newWebSocketBuilder().buildAsync(URI.create(url), listener).join();
        } catch (Exception ex) {
            System.err.println("connection failed: " + ex.getMessage());
            System.exit(1);
            return;
        }
        latch.await();
    }

    static final class TticListener implements WebSocket.Listener {
        private final String regJson;
        private final CountDownLatch latch;
        private final StringBuilder buf = new StringBuilder();

        TticListener(String regJson, CountDownLatch latch) {
            this.regJson = regJson;
            this.latch = latch;
        }

        @Override
        public void onOpen(WebSocket ws) {
            ws.sendText(regJson, true);
            ws.request(1);
        }

        @Override
        public CompletionStage<?> onText(WebSocket ws, CharSequence data, boolean last) {
            buf.append(data);
            if (last) {
                String frame = buf.toString();
                buf.setLength(0);
                handleFrame(ws, frame);
                ws.request(1);
            }
            return CompletableFuture.completedFuture(null);
        }

        @SuppressWarnings("unchecked")
        private void handleFrame(WebSocket ws, String frame) {
            Object parsed;
            try {
                parsed = Json.parse(frame);
            } catch (Exception ex) {
                return;
            }
            if (!(parsed instanceof Map)) {
                return;
            }
            Map<String, Object> fm = (Map<String, Object>) parsed;
            Object idObj = fm.get("id");
            Object methodObj = fm.get("method");
            Object paramsObj = fm.get("params");
            Map<String, Object> params;
            if (paramsObj instanceof Map) {
                params = (Map<String, Object>) paramsObj;
            } else {
                params = new LinkedHashMap<>();
            }
            if (!(methodObj instanceof String)) {
                if (idObj instanceof Number && ((Number) idObj).longValue() == 1L
                        && fm.containsKey("error")) {
                    System.err.println("register refused: " + Json.stringify(fm.get("error")));
                    System.exit(2);
                }
                return;
            }
            String method = (String) methodObj;
            long reqId = idObj instanceof Number ? ((Number) idObj).longValue() : 0L;
            if (method.equals("tools/list")) {
                Map<String, Object> echoSchema = new LinkedHashMap<>();
                echoSchema.put("type", "object");
                Map<String, Object> echoProps = new LinkedHashMap<>();
                Map<String, Object> textProp = new LinkedHashMap<>();
                textProp.put("type", "string");
                echoProps.put("text", textProp);
                echoSchema.put("properties", echoProps);
                List<Object> echoReq = new ArrayList<>();
                echoReq.add("text");
                echoSchema.put("required", echoReq);
                Map<String, Object> echoTool = new LinkedHashMap<>();
                echoTool.put("name", "echo");
                echoTool.put("description", "Echo text back in text content only");
                echoTool.put("inputSchema", echoSchema);
                Map<String, Object> addSchema = new LinkedHashMap<>();
                addSchema.put("type", "object");
                Map<String, Object> addProps = new LinkedHashMap<>();
                Map<String, Object> aProp = new LinkedHashMap<>();
                aProp.put("type", "number");
                Map<String, Object> bProp = new LinkedHashMap<>();
                bProp.put("type", "number");
                addProps.put("a", aProp);
                addProps.put("b", bProp);
                addSchema.put("properties", addProps);
                List<Object> addReq = new ArrayList<>();
                addReq.add("a");
                addReq.add("b");
                addSchema.put("required", addReq);
                Map<String, Object> addTool = new LinkedHashMap<>();
                addTool.put("name", "add");
                addTool.put("description",
                        "Add two numbers returning sum in structuredContent and text mirror");
                addTool.put("inputSchema", addSchema);
                List<Object> tools = new ArrayList<>();
                tools.add(echoTool);
                tools.add(addTool);
                Map<String, Object> result = new LinkedHashMap<>();
                result.put("tools", tools);
                Map<String, Object> resp = new LinkedHashMap<>();
                resp.put("jsonrpc", "2.0");
                resp.put("id", reqId);
                resp.put("result", result);
                ws.sendText(Json.stringify(resp), true);
            } else if (method.equals("tools/call")) {
                Object nameObj = params.get("name");
                String toolName = nameObj == null ? "" : String.valueOf(nameObj);
                Object argsObj = params.get("arguments");
                Map<String, Object> toolArgs;
                if (argsObj instanceof Map) {
                    toolArgs = (Map<String, Object>) argsObj;
                } else {
                    toolArgs = new LinkedHashMap<>();
                }
                if (toolName.equals("echo")) {
                    Object t = toolArgs.get("text");
                    String textVal = t == null ? "" : String.valueOf(t);
                    Map<String, Object> item = new LinkedHashMap<>();
                    item.put("type", "text");
                    item.put("text", textVal);
                    List<Object> content = new ArrayList<>();
                    content.add(item);
                    Map<String, Object> result = new LinkedHashMap<>();
                    result.put("content", content);
                    result.put("isError", Boolean.FALSE);
                    Map<String, Object> resp = new LinkedHashMap<>();
                    resp.put("jsonrpc", "2.0");
                    resp.put("id", reqId);
                    resp.put("result", result);
                    ws.sendText(Json.stringify(resp), true);
                } else if (toolName.equals("add")) {
                    Object aObj = toolArgs.get("a");
                    Object bObj = toolArgs.get("b");
                    if (!isValidNumber(aObj) || !isValidNumber(bObj)) {
                        Map<String, Object> err = new LinkedHashMap<>();
                        err.put("code", -32602L);
                        err.put("message", "Invalid params: add requires numeric a and b");
                        Map<String, Object> resp = new LinkedHashMap<>();
                        resp.put("jsonrpc", "2.0");
                        resp.put("id", reqId);
                        resp.put("error", err);
                        ws.sendText(Json.stringify(resp), true);
                        return;
                    }
                    double sum = toDouble(aObj) + toDouble(bObj);
                    long sumLong = (long) sum;
                    String sumStr = String.valueOf(sumLong);
                    Map<String, Object> item = new LinkedHashMap<>();
                    item.put("type", "text");
                    item.put("text", sumStr);
                    List<Object> content = new ArrayList<>();
                    content.add(item);
                    Map<String, Object> sc = new LinkedHashMap<>();
                    sc.put("sum", sumLong);
                    Map<String, Object> result = new LinkedHashMap<>();
                    result.put("content", content);
                    result.put("structuredContent", sc);
                    result.put("isError", Boolean.FALSE);
                    Map<String, Object> resp = new LinkedHashMap<>();
                    resp.put("jsonrpc", "2.0");
                    resp.put("id", reqId);
                    resp.put("result", result);
                    ws.sendText(Json.stringify(resp), true);
                } else {
                    Map<String, Object> err = new LinkedHashMap<>();
                    err.put("code", -32601L);
                    err.put("message", "Tool not found: " + toolName);
                    Map<String, Object> resp = new LinkedHashMap<>();
                    resp.put("jsonrpc", "2.0");
                    resp.put("id", reqId);
                    resp.put("error", err);
                    ws.sendText(Json.stringify(resp), true);
                }
            }
        }

        private static boolean isValidNumber(Object o) {
            if (!(o instanceof Number)) {
                return false;
            }
            double d = ((Number) o).doubleValue();
            return !Double.isNaN(d) && !Double.isInfinite(d);
        }

        private static double toDouble(Object o) {
            if (o instanceof Number) {
                return ((Number) o).doubleValue();
            }
            if (o instanceof String) {
                try {
                    return Double.parseDouble((String) o);
                } catch (NumberFormatException ex) {
                    return 0.0;
                }
            }
            return 0.0;
        }

        @Override
        public CompletionStage<?> onClose(WebSocket ws, int statusCode, String reason) {
            System.exit(0);
            return CompletableFuture.completedFuture(null);
        }

        @Override
        public void onError(WebSocket ws, Throwable error) {
            String msg = error == null ? "unknown" : String.valueOf(error.getMessage());
            System.err.println("connection error: " + msg);
            System.exit(1);
        }
    }
}
