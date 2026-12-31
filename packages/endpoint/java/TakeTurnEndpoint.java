// TakeTurn endpoint 1.0.0 for Java. MIT license. Does nothing unless the game is started with ?taketurn=1.
//
// Lets TakeTurn (https://github.com/FavurDev/taketurn) read your running game and act in it. For libGDX and any other
// desktop game in Java 17 or newer, or in Kotlin. Copy this one file beside your game's main class, and put the
// "package ..." line of that class above the imports. In libGDX, the launcher hands its arguments to the game:
//
//     new Lwjgl3Application(new MyGame(args), config);           // in main(String[] args)
//     public MyGame(String... args) { this.args = args; }        // in MyGame, which is your ApplicationAdapter or Game
//
//     final TakeTurnEndpoint.Stick move = new TakeTurnEndpoint.Stick();     // your input code asks these beside the keys:
//     final TakeTurnEndpoint.Button jump = new TakeTurnEndpoint.Button();   // if (Gdx.input.isKeyPressed(SPACE) || jump.down())
//     TakeTurnEndpoint taketurn;
//     record Look(Vector2 player, int score, boolean over) {}    // what a good player looks at. A Map is fine too
//
//     taketurn = new TakeTurnEndpoint("My Game", "1.0.0", title -> Gdx.graphics.setTitle(title));    // in create()
//     taketurn.state(() -> new Look(player, score, over));
//     taketurn.about("player", "z is the height on screen. 0 is the ground");
//     taketurn.stick("move", "Walk. Holds until changed. 0 stops", move, false);
//     taketurn.button("jump", "Jump, from the ground", jump);
//     taketurn.tool("reset", "Start again", Map.of("seed", 1), args -> newGame(args.whole("seed")));
//     taketurn.start(args);
//
//     taketurn.frame();                                          // the first line of render(), before the game moves
//
// Then: gradlew lwjgl3:run --args="?taketurn=1". In Kotlin it is the same, and mapOf takes the place of the record:
//
//     taketurn = TakeTurnEndpoint("My Game", "1.0.0") { Gdx.graphics.setTitle(it) }
//     taketurn.state { mapOf("player" to player, "score" to score, "over" to over) }
//     taketurn.tool("reset", "Start again", mapOf("seed" to 1)) { newGame(it.whole("seed")) }
//
// It talks to 127.0.0.1 and to no other address, on a thread of its own, and it only answers what it is asked.

import java.io.*;
import java.lang.reflect.*;
import java.net.*;
import java.net.Proxy; // reflect has one too
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.atomic.AtomicReference;
import java.util.concurrent.locks.LockSupport;
import java.util.function.*;
import java.util.regex.*;
import java.util.stream.Collectors;

public final class TakeTurnEndpoint {
    private static final int WAIT = 5000; // for one step of connecting (ms)
    private static final Pattern SPECIAL = Pattern.compile("[\"\\\\\0-\37]"); // what may not stand in a JSON text as it is

    /** A key that TakeTurn can hold down. Your input code asks it beside the real one. */
    public static final class Button {
        private boolean down, justDown;
        private long until;
        /** Called when it goes down and when it comes up, for a game that waits for events, as an InputProcessor does. */
        public Runnable changed = () -> {};
        public boolean down() { return down; }
        /** True only in the frame in which it went down. */
        public boolean justDown() { return justDown; }
        private void set(boolean now) {
            if (down == now) return;
            down = justDown = now;
            changed.run();
        }
    }

    /** A direction that TakeTurn can hold. x and z go from -1 to 1. */
    public static final class Stick {
        private float x, z;
        public Runnable changed = () -> {};
        public float x() { return x; }
        public float z() { return z; }
        private void set(float newX, float newZ) {
            if (x == newX && z == newZ) return;
            x = Math.max(-1, Math.min(1, newX));
            z = Math.max(-1, Math.min(1, newZ));
            changed.run();
        }
    }

    /** What an action was asked with. Types are checked and defaults filled in. */
    public static final class Args {
        private final String name;
        private final Map<String, Object> values;
        private Object answer = Map.of();
        private volatile boolean done;
        private Args(String name, Map<String, Object> values) { this.name = name; this.values = values; }
        public float number(String name) { return ((Number) values.get(name)).floatValue(); }
        public int whole(String name) { return ((Number) values.get(name)).intValue(); }
        /** A String, a Boolean, a List or a Map. */
        public Object get(String name) { return values.get(name); }
        /** Tell the agent something: a Map. Map.of("error", "why") when the game cannot do it. */
        public void answer(Object told) { answer = told; }
    }

    private record Tool(String about, Map<String, Object> args) {}
    private record Json(String text) {} // JSON already

    /** For a game that needs many frames to load: false until it can play. A reset is answered when this is true again. */
    public BooleanSupplier ready = () -> true;
    private final String name, version;
    private final Consumer<String> setTitle;
    private Supplier<?> look = Map::of;
    private final Map<String, Object> about = new LinkedHashMap<>();
    private final Map<String, Tool> actions = new LinkedHashMap<>(), tools = new LinkedHashMap<>();
    private final Map<String, Tool> all = new LinkedHashMap<>(); // stays empty when nobody asked for TakeTurn
    private final Map<String, Consumer<Args>> runs = new HashMap<>();
    private final List<Button> buttons = new ArrayList<>();
    private final List<Stick> sticks = new ArrayList<>();
    private Args doing; // the call that the game's thread is at
    private boolean moved; // the action "move" was asked for

    // The two threads share what is below
    private final AtomicReference<Args> asked = new AtomicReference<>(); // it waits for the next frame
    private volatile String title, mark = "", state = "{}"; // the state as JSON, from the last frame
    private volatile Map<String, Object> crash, shown, told; // the error, the one in the last answer, and the one that was sent
    private volatile boolean isReady, connected, lineEnded, dying;
    private volatile Thread game, socket;
    private volatile long lastFrame = System.nanoTime();

    // --- What the game shares. Call these before start ---
    /** name: your window's title. setTitle: changes that title. */
    public TakeTurnEndpoint(String name, String version, Consumer<String> setTitle) {
        this.name = title = name;
        this.version = version;
        this.setTitle = setTitle;
    }
    /** A Map, a record or an object with public fields. In it: numbers, text, lists, and more of the same.
     *  An object that has just an x and a y, such as a Vector2, is told as x and z. */
    public void state(Supplier<?> look) { this.look = look; }
    /** What a value of the state means, in a few words. */
    public void about(String value, Object meaning) { about.put(value, meaning); }
    /** What the player can do. args: each name with its default, which gives the type: 0.0 is a number, 0 a whole one, then
     *  "" and false. Or a Map with a JSON schema. */
    public void action(String name, String about, Map<String, ?> args, Consumer<Args> run) { add(actions, name, about, args, run); }
    /** The same for a tester. Every game needs a "reset". The same seed should make the same run. */
    public void tool(String name, String about, Map<String, ?> args, Consumer<Args> run) { add(tools, name, about, args, run); }
    /** One press. It stays down for 0.1 s, or as long as a rule says. */
    public void button(String name, String about, Button button) {
        buttons.add(button);
        action(name, about, Map.of("seconds", map("type", "number", "default", 0.1, "minimum", 0.02, "maximum", 10)), args -> {
            if (button.down) return; // asked again while it is down: it is the same press
            button.until = System.nanoTime() + (long) (args.number("seconds") * 1e9);
            button.set(true);
        });
    }
    /** Walking. fromAbove: the game is seen from above, so there is a z too. */
    public void stick(String name, String about, Stick stick, boolean fromAbove) {
        sticks.add(stick);
        action(name, about, fromAbove ? map("x", 0.0, "z", 0.0) : map("x", 0.0),
            args -> stick.set(args.number("x"), fromAbove ? args.number("z") : 0));
    }
    private void add(Map<String, Tool> list, String name, String about, Map<String, ?> args, Consumer<Args> run) {
        Map<String, Object> schemas = new LinkedHashMap<>();
        args.forEach((key, given) -> schemas.put(key, given instanceof Map ? given : map("type", type(given), "default", given)));
        list.put(name, new Tool(about, schemas));
        runs.put(name, run);
    }
    /** Start, when somebody asked for it. args: what main got. */
    public void start(String... args) {
        if (!all.isEmpty() || !Arrays.asList(args).contains("?taketurn=1") && env("TAKETURN_TTIC_URL") == null) return;
        if (!tools.containsKey("reset"))
            tool("reset", "This game has none", Map.of(), call -> call.answer(map("error", "this game has no reset")));
        all.putAll(tools);
        all.putAll(actions);
        all.put("get_state", new Tool("The game now. describe explains it", Map.of()));
        all.put("describe", new Tool("What each value and action means", Map.of()));
        all.put("set_acts", new Tool("Who presses", Map.of("acts", map("type", "string", "enum", List.of("driver", "keys", "both")))));
        all.put("taketurn.state", new Tool("get_state, under state", Map.of()));
        all.put("taketurn.readiness", new Tool("Can it take a reset?", Map.of()));
        all.put("taketurn.reset", new Tool("reset, by seed", Map.of("seed", map("type", "integer", "default", 0))));
        catchErrors();
        socket = new Thread(this::keepConnected, "TakeTurn");
        socket.setDaemon(true); // it does not keep a game alive that wants to end
        socket.start();
    }

    // --- On the game's thread ---
    /** Call this once a frame, on the game's thread, before the game reads its input. It does what the agent asked, copies
     *  the state, and only then answers, so that the first look after a reset shows the new run. */
    public void frame() {
        if (all.isEmpty()) return;
        game = Thread.currentThread();
        lastFrame = System.nanoTime();
        dying = false; // a window's thread, as in Swing, lives on after an error
        if (lineEnded) letGo();
        lineEnded = false;
        boolean cameUp = false; // then the game first sees one frame without the button
        for (Button button : buttons) {
            button.justDown = false;
            boolean over = button.down && System.nanoTime() - button.until >= 0;
            if (over) button.set(false);
            cameUp |= over;
        }
        String now = name + mark;
        if (!now.equals(title)) setTitle.accept(title = now);
        if (doing == null && !cameUp && ready.getAsBoolean() && (doing = asked.getAndSet(null)) != null) act(doing);
        isReady = ready.getAsBoolean();
        if (!isReady) return;
        try {
            state = object(look.get());
        } catch (RuntimeException error) {
            crashed(error);
        }
        if (doing == null) return;
        if (doing.name.equals("reset") && error(doing.answer) == null) crash = null;
        doing.done = true;
        doing = null;
        LockSupport.unpark(socket);
    }
    private void act(Args call) {
        if (call.name.equals("reset")) letGo();
        moved |= call.name.equals("move");
        try {
            runs.get(call.name).accept(call);
        } catch (RuntimeException error) {
            crashed(error);
            call.answer(map("error", error.toString()));
        }
    }
    /** Let go of every button and stick. A "move" of your own is called with its defaults, when it has them all: they mean
     *  "stand still". */
    public void letGo() {
        for (Button button : buttons) button.set(false);
        for (Stick stick : sticks) stick.set(0, 0);
        if (!moved) return;
        moved = false;
        Map<String, Object> still = new HashMap<>();
        try {
            if (check(all.get("move").args, still) == null) runs.get("move").accept(new Args("move", still));
        } catch (RuntimeException error) {
            System.err.println("TakeTurn: " + error);
        }
    }

    // --- An error that the game did not catch ---
    /** Call this where you catch an error of the game yourself. The first one wins. Later ones are counted. */
    public synchronized void crashed(Throwable error) {
        while (error.getCause() != null) error = error.getCause(); // libGDX wraps some
        Map<String, Object> last = parse(state), now = crash != null ? new LinkedHashMap<>(crash)
            : map("message", error.toString(), "where", where(error.getStackTrace()), "step", last.get("step"), "t", last.get("time"));
        if (crash != null) now.merge("more", 1, (more, one) -> (Integer) more + 1);
        crash = now;
    }
    /** The first line of a stack that is not Java's or the engine's own, as "Player.java:88". */
    private static String where(StackTraceElement[] stack) {
        if (stack.length == 0) return null;
        Pattern others = Pattern.compile("^(java|javax|jdk|sun|kotlin|com\\.badlogic\\.gdx|org\\.lwjgl)\\.");
        StackTraceElement at = Arrays.stream(stack).filter(one -> !others.matcher(one.getClassName()).find()).findFirst().orElse(stack[0]);
        return at.getFileName() == null ? at.getClassName() + "." + at.getMethodName() : at.getFileName() + ":" + at.getLineNumber();
    }
    /** Such an error ends the game's thread. Hold the end back until one get_state has told it, for a second at most. */
    private void catchErrors() {
        Thread.UncaughtExceptionHandler before = Thread.getDefaultUncaughtExceptionHandler();
        Thread.setDefaultUncaughtExceptionHandler((thread, error) -> {
            crashed(error);
            boolean ends = thread == game;
            dying |= ends;
            try {
                for (int i = 0; i < 100 && ends && connected && told != crash; i++) Thread.sleep(10);
            } catch (InterruptedException hurry) { // somebody wants the thread gone now
            }
            if (before != null) before.uncaughtException(thread, error);
            else error.printStackTrace(); // as Java does when there is no handler
        });
    }

    // --- The socket's thread: finding the host ---
    private void keepConnected() {
        try {
            if (env("TAKETURN_TTIC_URL") != null) { // the TakeTurn library says where to connect in this way
                talk(env("TAKETURN_TTIC_URL"), env("TAKETURN_TTIC_SESSION"), env("TAKETURN_TTIC_TOKEN"));
                return;
            }
            String page = UUID.randomUUID().toString();
            for (int tries = 1, pause; ; Thread.sleep(pause)) {
                Map<String, Object> found = findHost(page, tries);
                if ("replaced".equals(found.get("error"))) return; // a newer window of the game has the connection
                boolean twins = "ambiguous".equals(found.get("error")); // two windows look the same: the host wants a mark in ours
                if (twins) mark = " " + found.get("code");
                pause = twins ? 250 : 1000; // a command waits three seconds for a game that is looking for its host
                if (!(found.get("url") instanceof String url)) continue;
                String how = talk(url, found.get("session"), found.get("token"));
                if (how.equals("refused")) return;
                pause = how.equals("failed") && tries == 3 ? 2000 : 250;
                tries = how.equals("served") ? 1 : Math.min(tries + 1, 3);
            }
        } catch (InterruptedException | RuntimeException error) { // never the game's problem
            System.err.println("TakeTurn stopped: " + error.getClass().getSimpleName());
        }
    }
    /** The first host that says where to connect, or why not yet. Empty when there is none. */
    private Map<String, Object> findHost(String page, int tries) {
        String path = "/connect?name=" + encoded(name) + "&title=" + encoded(title) + "&page=" + page + "&try=" + tries
            + "&pid=" + ProcessHandle.current().pid();
        if (env("TAKETURN_PORT") != null) return getJson(Integer.parseInt(env("TAKETURN_PORT")), path);
        for (int port = 47800; port <= 47809; port++) { // taketurn-host listens on the first free one
            Map<String, Object> found = getJson(port, path);
            if (found.containsKey("url") || found.containsKey("error")) return found;
        }
        return Map.of();
    }
    /** One GET. Empty when nobody is there, or when the answer is not a JSON object. */
    private static Map<String, Object> getJson(int port, String path) {
        try (Socket socket = new Socket(Proxy.NO_PROXY)) {
            dial(socket, port, 2 * WAIT, path, "Connection: close");
            String answer = new String(socket.getInputStream().readNBytes(1 << 20), StandardCharsets.UTF_8);
            return parse(answer.substring(answer.indexOf("\r\n\r\n") + 4));
        } catch (IOException | RuntimeException nobody) {
            return Map.of();
        }
    }
    /** Connect to this computer, and to nothing else, and ask for a path. */
    private static void dial(Socket socket, int port, int patience, String path, String more) throws IOException {
        // Windows takes two seconds to say that a port is closed. An open one answers at once.
        socket.connect(new InetSocketAddress(InetAddress.getByAddress(new byte[] {127, 0, 0, 1}), port), 100);
        socket.setTcpNoDelay(true);
        socket.setSoTimeout(patience);
        socket.getOutputStream().write(("GET " + path + " HTTP/1.1\r\nHost: 127.0.0.1:" + port + "\r\nOrigin: http://127.0.0.1\r\n"
            + more + "\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
    }
    private static String encoded(String text) { return URLEncoder.encode(text, StandardCharsets.UTF_8); }
    private static String env(String name) { return "".equals(System.getenv(name)) ? null : System.getenv(name); }

    // --- The connection. Java's own WebSocket is a module that the small Java inside a finished game may not have ---
    /** One connection, from dialing to its end: "served", "failed" or "refused". */
    private String talk(String url, Object session, Object token) {
        Matcher place = Pattern.compile("ws://127\\.0\\.0\\.1:(\\d{1,5})(/\\S*)").matcher(url);
        if (!place.matches()) return "refused";
        try (Socket socket = new Socket(Proxy.NO_PROXY)) {
            dial(socket, Integer.parseInt(place.group(1)), WAIT, place.group(2),
                "Connection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==");
            DataInputStream in = new DataInputStream(new BufferedInputStream(socket.getInputStream()));
            StringBuilder head = new StringBuilder();
            while (head.indexOf("\r\n\r\n") < 0) head.append((char) in.readUnsignedByte());
            if (!head.toString().startsWith("HTTP/1.1 101")) return "failed";
            say(socket, map("id", 1, "method", "taketurn/register", "params", map("sessionId", session, "token", token,
                "protocolVersion", List.of(1), "application", map("name", name, "version", version, "language", "java"))));
            Map<String, Object> reply = parse(hear(socket, in)), error = part(reply, "error");
            if (!"registered".equals(part(reply, "result").get("status"))) {
                System.err.println("TakeTurn: the host refused this game: " + error.get("message"));
                return Long.valueOf(-32600).equals(error.get("code")) ? "refused" : "failed";
            }
            socket.setSoTimeout(0);
            mark = "";
            connected = true;
            while (true) {
                Map<String, Object> request = parse(hear(socket, in));
                if (request.get("id") == null || !(request.get("method") instanceof String method)) continue;
                Map<String, Object> answer = answer(method, part(request, "params"));
                answer.put("id", request.get("id"));
                say(socket, answer);
                told = shown;
            }
        } catch (IOException | RuntimeException over) { // the game plays on
            return connected ? "served" : "failed";
        } finally {
            connected = false;
            lineEnded = true;
        }
    }
    /** The next text. Throws when the connection is over. */
    private static String hear(Socket socket, DataInputStream in) throws IOException {
        ByteArrayOutputStream text = new ByteArrayOutputStream();
        while (true) {
            int first = in.readUnsignedByte(), kind = first & 15; // 0 and 1 are text, 8 a goodbye, 9 a ping, 10 a pong
            long size = in.readUnsignedByte();
            if (size > 125) size = size == 126 ? in.readUnsignedShort() : in.readLong();
            if (size < 0 || size > 1 << 24) throw new IOException("too long");
            byte[] part = new byte[(int) size];
            in.readFully(part);
            if (kind == 8 || kind == 9) send(socket, kind == 9 ? 10 : 8, part);
            if (kind == 8) throw new EOFException();
            if (kind < 3) text.write(part);
            if (kind < 3 && first > 127) return text.toString(StandardCharsets.UTF_8);
        }
    }
    private static void say(Socket socket, Map<String, Object> message) throws IOException {
        message.put("jsonrpc", "2.0");
        send(socket, 1, write(message, 0).getBytes(StandardCharsets.UTF_8));
    }
    private static void send(Socket socket, int kind, byte[] body) throws IOException {
        ByteArrayOutputStream whole = new ByteArrayOutputStream();
        DataOutputStream out = new DataOutputStream(whole);
        out.writeByte(128 | kind);
        out.writeByte(128 | (body.length < 126 ? body.length : body.length < 65536 ? 126 : 127));
        if (body.length >= 65536) out.writeLong(body.length);
        else if (body.length >= 126) out.writeShort(body.length);
        out.writeInt(0); // the mask, which is there to protect proxies. There is none here, and zeros change nothing
        out.write(body);
        socket.getOutputStream().write(whole.toByteArray());
    }

    // --- The answers ---
    private Map<String, Object> answer(String method, Map<String, Object> params) {
        if (method.equals("resources/list")) return map("result", map("resources", List.of()));
        if (method.equals("tools/list")) return map("result", map("tools", all.keySet().stream().map(this::listed).toList()));
        if (!method.equals("tools/call")) return wrong(-32601, "Method not found: " + method);
        String key = String.valueOf(params.get("name"));
        Map<String, Object> args = part(params, "arguments");
        if (!all.containsKey(key)) return wrong(-32601, "Tool not found: " + key);
        String why = check(all.get(key).args, args);
        if (why == null && key.equals("taketurn.reset")) why = check(tools.get("reset").args, args);
        if (why != null) return wrong(-32602, "Invalid params: " + why);
        Object body = switch (key) { // a look does not wait for the game
            case "get_state" -> now();
            case "taketurn.state" -> map("state", now());
            case "taketurn.readiness" -> isReady ? map("ready", true) : map("ready", false, "detail", "loading");
            case "set_acts" -> map("acts", args.get("acts"));
            case "describe" -> map("name", name, "version", version, "about", about, "actions", actions, "tools", tools,
                "profile", List.of("taketurn.readiness", "taketurn.state", "taketurn.reset"),
                "notes", List.of("State moves between two reads unless the game is paused or over."));
            case "taketurn.reset" -> inGame(new Args("reset", args));
            default -> inGame(new Args(key, args));
        };
        String error = error(body);
        if (key.equals("taketurn.reset") && error == null) body = map("reset", true);
        String text = object(body);
        return map("result", map("content", List.of(map("type", "text", "text", error != null ? error : text)),
            "structuredContent", new Json(text), "isError", error != null));
    }
    private static Map<String, Object> wrong(int code, String why) { return map("error", map("code", code, "message", why)); }
    private static String error(Object answer) {
        return answer instanceof Map<?, ?> map && map.get("error") != null ? map.get("error").toString() : null;
    }
    private Object listed(String key) {
        Map<String, Object> args = all.get(key).args;
        return map("name", key, "description", all.get(key).about, "inputSchema", map("type", "object", "properties", args,
            "required", args.keySet().stream().filter(arg -> !part(args, arg).containsKey("default")).toList()));
    }
    /** The state as the last frame left it. */
    private Json now() {
        shown = crash;
        return new Json(state.substring(0, state.length() - 1) + (state.length() > 2 ? "," : "") + "\"crash\":" + write(shown, 0) + "}");
    }
    /** Give a call to the game's thread, and wait for the frame that does it. */
    private Object inGame(Args call) {
        asked.set(call);
        // Once the game has taken the call it may need as long as it likes
        while (!call.done && !dying && (asked.get() == null || System.nanoTime() - lastFrame < WAIT * 1_000_000L))
            LockSupport.parkNanos(20_000_000);
        asked.set(null);
        if (call.done) return call.answer;
        return map("error", dying ? "The game crashed. get_state tells where" : "The game drew no frame in 5 seconds");
    }
    /** Fills in the defaults. Says what is wrong with the arguments, or null when they are right. */
    private static String check(Map<String, Object> schemas, Map<String, Object> args) {
        for (String key : schemas.keySet()) {
            Map<String, Object> schema = part(schemas, key);
            if (!args.containsKey(key) && !schema.containsKey("default")) return "missing '" + key + "'";
            Object given = args.containsKey(key) ? args.get(key) : schema.get("default"), type = schema.getOrDefault("type", type(given));
            double number = given instanceof Number some ? some.doubleValue() : Double.NaN;
            if (type.equals("integer") && number == Math.rint(number)) given = (long) number; // 3.0 is one too
            String must = "'" + key + "' must be ", told = write(given, 0);
            if (!type.equals(type(given)) && !(type.equals("number") && given instanceof Number)) return must + "of type " + type;
            if (schema.get("enum") instanceof List<?> words
                && words.stream().noneMatch(one -> write(one, 0).equals(told))) return must + "one of " + words;
            if (schema.get("minimum") instanceof Number least && number < least.doubleValue()) return must + least + " or more";
            if (schema.get("maximum") instanceof Number most && number > most.doubleValue()) return must + most + " or less";
            args.put(key, given);
        }
        return null;
    }
    private static String type(Object value) {
        return value == null ? "null" : value instanceof String ? "string" : value instanceof Boolean ? "boolean"
            : value instanceof List ? "array" : value instanceof Map ? "object"
            : value instanceof Integer || value instanceof Long ? "integer" : "number";
    }

    // --- JSON ---
    private static Map<String, Object> map(Object... pairs) {
        Map<String, Object> out = new LinkedHashMap<>();
        for (int i = 0; i < pairs.length; i += 2) out.put((String) pairs[i], pairs[i + 1]);
        return out;
    }
    @SuppressWarnings("unchecked") // the keys of JSON are text
    private static Map<String, Object> part(Map<String, Object> from, String key) {
        return from.get(key) instanceof Map<?, ?> map ? (Map<String, Object>) map : new LinkedHashMap<>();
    }
    /** JSON for a Map, or for anything that looks like one. Something else goes under "value". */
    private static String object(Object value) {
        String text = write(value, 0);
        return text.startsWith("{") ? text : "{\"value\":" + text + "}";
    }
    private static String write(Object value, int depth) {
        if (value instanceof Json ready) return ready.text;
        if (value instanceof Double || value instanceof Float) {
            double number = ((Number) value).doubleValue();
            return !Double.isFinite(number) ? "null" : "" + (Math.abs(number) < 1e9 ? Math.rint(number * 10000) / 10000 : number);
        }
        if (value == null || value instanceof Number || value instanceof Boolean) return String.valueOf(value);
        if (depth > 9) return "null"; // objects that point at each other have no end
        StringJoiner list = new StringJoiner(",", "[", "]"), pairs = new StringJoiner(",", "{", "}");
        if (value instanceof Iterable<?> many) { // libGDX's own Array is one too
            for (Object one : many) list.add(write(one, depth + 1));
        } else if (value.getClass().isArray()) {
            for (int i = 0; i < Array.getLength(value); i++) list.add(write(Array.get(value, i), depth + 1));
        } else {
            Map<?, ?> values = value instanceof Map<?, ?> map ? map : fields(value);
            values.forEach((key, one) -> pairs.add(quoted(key) + ":" + write(one, depth + 1)));
            if (values.isEmpty() && !(value instanceof Map)) return quoted(value); // text, an enum, or what we do not know
            return pairs.toString();
        }
        return list.toString();
    }
    /** The values of a record, or the public fields of an object. */
    private static Map<String, Object> fields(Object value) {
        Map<String, Object> out = new LinkedHashMap<>();
        try {
            for (Field one : value instanceof Record ? value.getClass().getDeclaredFields() : value.getClass().getFields())
                if (!Modifier.isStatic(one.getModifiers()) && one.trySetAccessible()) out.put(one.getName(), one.get(value));
        } catch (IllegalAccessException closed) { // then it is told as text
        }
        if (out.keySet().equals(Set.of("x", "y"))) out.put("z", out.remove("y")); // as in every TakeTurn file
        return out;
    }
    private static String quoted(Object text) {
        return '"' + SPECIAL.matcher(String.valueOf(text)).replaceAll(one ->
            Matcher.quoteReplacement(String.format("\\u%04x", (int) one.group().charAt(0)))) + '"';
    }
    /** A JSON object. Empty when it is anything else. */
    private static Map<String, Object> parse(String text) {
        try {
            Matcher words = Pattern.compile("\"(?:[^\"\\\\]++|\\\\.)*+\"|[\\[\\]{}:,]|[^\\s\\[\\]{}:,\"]+").matcher(text);
            return part(map("all", read(words.results().map(MatchResult::group).collect(Collectors.toCollection(ArrayDeque::new)))), "all");
        } catch (RuntimeException broken) {
            return new LinkedHashMap<>();
        }
    }
    private static Object read(Deque<String> words) {
        String word = words.pop();
        if (word.equals("{") || word.equals("[")) {
            Map<String, Object> map = new LinkedHashMap<>();
            List<Object> list = new ArrayList<>();
            while (!"]}".contains(words.element())) {
                Object one = read(words);
                if (words.element().equals(":")) {
                    words.pop();
                    map.put((String) one, read(words));
                } else list.add(one);
                if (words.element().equals(",")) words.pop();
            }
            words.pop();
            return word.equals("{") ? map : list;
        }
        if (word.equals("null")) return null;
        if (word.equals("true") || word.equals("false")) return word.equals("true");
        if (word.matches("-?\\d{1,18}")) return Long.valueOf(word);
        if (!word.startsWith("\"")) return Double.valueOf(word);
        return Pattern.compile("\\\\(?:u(....)|(/)|.)").matcher(word.substring(1, word.length() - 1)).replaceAll(one ->
            Matcher.quoteReplacement(one.group(1) != null ? "" + (char) Integer.parseInt(one.group(1), 16)
                : one.group(2) != null ? "/" : one.group().translateEscapes()));
    }
}
