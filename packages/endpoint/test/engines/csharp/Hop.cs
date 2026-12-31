// Hop: spikes roll in from the right. Jump over eight of them. A console program, with 60 steps a second.
//     dotnet run --project Hop.csproj -- ?taketurn=1
// --dies: an error in the loop is not caught, so it ends the program.

using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Threading;

static class Hop
{
    const float Ground = 420;
    const int ToWin = 8;

    struct Vector2 { public float X, Y; }

    static readonly TakeTurnStick move = new TakeTurnStick();
    static readonly TakeTurnButton jump = new TakeTurnButton();

    static Vector2 player;
    static float up, next, time;
    static List<float> spikes, gaps;
    static int passed, sent;
    static bool over, won, tripped;
    static string title = "Hop";

    static void Main(string[] args)
    {
        var taketurn = new TakeTurnEndpoint("Hop") { Title = () => title, SetTitle = t => title = t, State = State };
        taketurn.About["player"] = "z is the height on screen. 420 is the ground";
        taketurn.About["spike"] = "How far away the next spike is. null when there is none";
        taketurn.About["passed"] = "Spikes behind you. Eight win";
        if (args.Contains("own-move")) taketurn.AddAction("move", "Walk", a => { move.X = a.Number("x"); }, ("x", 0.0));
        else taketurn.AddStick("move", "Walk. Holds until changed. 0 stops", move);
        taketurn.AddButton("jump", "Jump, from the ground", jump);
        taketurn.AddAction("trip", "A mistake, for the test", _ => { tripped = true; });
        taketurn.AddTool("reset", "Start again. The same seed makes the same gaps", a => NewGame(a.Whole("seed")), ("seed", 1));
        taketurn.Start();

        NewGame(1);
        var clock = Stopwatch.StartNew();
        for (long steps = 0; ; steps++)
        {
            while (clock.Elapsed.TotalSeconds < steps / 60.0) Thread.Sleep(1);
            taketurn.Frame();
            if (args.Contains("--dies")) Play(1 / 60f);
            else
            {
                try { Play(1 / 60f); }
                catch (Exception error) { taketurn.Crashed(error); }
            }
        }
    }

    static void NewGame(int seed)
    {
        var random = new Random(seed);
        gaps = Enumerable.Range(0, ToWin).Select(_ => 0.9f + 0.7f * (float)random.NextDouble()).ToList();
        spikes = new List<float>();
        player = new Vector2 { X = 200, Y = Ground };
        up = time = 0;
        next = 1;
        passed = sent = 0;
        over = won = tripped = false;
    }

    static void Play(float delta)
    {
        if (over) return;
        if (tripped)
        {
            tripped = false;
            string nobody = null;
            Console.WriteLine(nobody.Length);
        }
        time += delta;
        player.X = Math.Clamp(player.X + move.X * 260 * delta, 40, 600);
        if (player.Y >= Ground && jump.Down) up = 640;
        up -= 1700 * delta;
        player.Y = Math.Min(player.Y - up * delta, Ground);
        next -= delta;
        if (next <= 0)
        {
            next = gaps[sent++ % ToWin];
            spikes.Add(1000);
        }
        for (var i = 0; i < spikes.Count; i++) spikes[i] -= 380 * delta;
        passed += spikes.RemoveAll(x => x < -20);
        if (spikes.Any(x => Math.Abs(x - player.X) < 30 && player.Y > Ground - 40)) over = true;
        else if (passed >= ToWin) over = won = true;
    }

    static Dictionary<string, object> State()
    {
        var ahead = spikes.Where(x => x > player.X - 40).Select(x => (float?)(x - player.X)).FirstOrDefault();
        return new Dictionary<string, object>
        {
            ["player"] = player, ["spike"] = ahead, ["passed"] = passed, ["gaps"] = gaps, ["time"] = time,
            ["over"] = over, ["won"] = won, ["killedBy"] = over && !won ? "spike" : null,
        };
    }
}
