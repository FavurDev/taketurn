// Hop: spikes roll in from the right. Jump over eight of them. It has no window, only its numbers.
//     javac -d build ../../../java/TakeTurnEndpoint.java Hop.java
//     java -cp build Hop "?taketurn=1"
// --catches: the loop catches its own errors and plays on. Without it an error ends the program.

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Map;
import java.util.Random;

final class Hop {
    static final float GROUND = 420, STEP = 1 / 60f;
    static final int TO_WIN = 8;

    /** As in libGDX: public fields. */
    static final class Vector2 {
        public float x = 200, y = GROUND;
    }

    record Look(Vector2 player, Float spike, int passed, float[] gaps, float time, boolean over, boolean won, String killedBy) {}

    final TakeTurnEndpoint.Stick move = new TakeTurnEndpoint.Stick();
    final TakeTurnEndpoint.Button jump = new TakeTurnEndpoint.Button();

    Vector2 player;
    float up, next, time;
    final List<Float> spikes = new ArrayList<>();
    final float[] gaps = new float[TO_WIN];
    int passed, sent;
    float own; // the walk, when the game takes "move" itself
    boolean over, won, tripped;

    public static void main(String[] args) throws InterruptedException {
        new Hop().run(args);
    }

    void run(String[] args) throws InterruptedException {
        newGame(1);
        TakeTurnEndpoint taketurn = new TakeTurnEndpoint("Hop", "1.0.0", title -> System.out.println("title: " + title));
        taketurn.state(this::look);
        taketurn.about("player", "z is the height on screen. 420 is the ground");
        taketurn.about("spike", "How far away the next spike is. null when there is none");
        taketurn.about("passed", "Spikes behind you. Eight win");
        if (Arrays.asList(args).contains("own-move")) taketurn.action("move", "Walk", Map.of("x", 0.0), asked -> own = asked.number("x"));
        else taketurn.stick("move", "Walk. Holds until changed. 0 stops", move, false);
        taketurn.button("jump", "Jump, from the ground", jump);
        taketurn.action("trip", "A mistake, for the test", Map.of(), asked -> tripped = true);
        taketurn.tool("reset", "Start again. The same seed makes the same gaps", Map.of("seed", 1), asked -> newGame(asked.whole("seed")));
        taketurn.start(args);

        boolean catches = Arrays.asList(args).contains("--catches");
        long began = System.nanoTime();
        for (long steps = 0; ; steps++) {
            while (System.nanoTime() - began < steps * 1e9 * STEP) Thread.sleep(1);
            taketurn.frame();
            try {
                play();
            } catch (RuntimeException error) {
                if (!catches) throw error;
                taketurn.crashed(error);
            }
        }
    }

    void newGame(int seed) {
        Random random = new Random(seed);
        for (int i = 0; i < TO_WIN; i++) gaps[i] = 0.9f + 0.7f * random.nextFloat();
        spikes.clear();
        player = new Vector2();
        up = time = 0;
        next = 1;
        passed = sent = 0;
        over = won = tripped = false;
    }

    void play() {
        if (over) return;
        if (tripped) {
            tripped = false;
            System.out.println(spikes.get(99));
        }
        time += STEP;
        player.x = Math.max(40, Math.min(600, player.x + (move.x() + own) * 260 * STEP));
        if (player.y >= GROUND && jump.down()) up = 640;
        up -= 1700 * STEP;
        player.y = Math.min(player.y - up * STEP, GROUND);
        next -= STEP;
        if (next <= 0) {
            next = gaps[sent++ % TO_WIN];
            spikes.add(1000f);
        }
        spikes.replaceAll(spike -> spike - 380 * STEP);
        while (!spikes.isEmpty() && spikes.get(0) < -20) {
            spikes.remove(0);
            passed++;
        }
        boolean hit = player.y > GROUND - 40 && spikes.stream().anyMatch(spike -> Math.abs(spike - player.x) < 30);
        won = !hit && passed >= TO_WIN;
        over = hit || won;
    }

    Look look() {
        Float ahead = spikes.stream().map(spike -> spike - player.x).filter(away -> away > -40).findFirst().orElse(null);
        return new Look(player, ahead, passed, gaps, time, over, won, over && !won ? "spike" : null);
    }
}
