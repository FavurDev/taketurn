// Hop: spikes roll in from the right. Jump over eight of them. A console program at 60 frames a second.
// "hop" catches its error around the step and plays on. "hop --dies" does not, so the error ends it.
#include "taketurn.hpp"

#include <algorithm>
#include <iostream>
#include <random>
#include <string>
#include <utility>

struct Vector2 { float x, y; };

struct Hop {
    static constexpr float GROUND = 420;
    static constexpr int TO_WIN = 8;

    Vector2 player{200, GROUND};
    std::vector<float> spikes;
    std::vector<double> gaps;
    float up = 0, next = 1;
    double time = 0;
    int passed = 0, sent = 0;
    bool over = false, won = false, tripped = false;

    explicit Hop(unsigned seed) {
        std::mt19937 random(seed);
        for (int i = 0; i < TO_WIN; i++) gaps.push_back(0.9 + random() % 701 / 1000.0);
    }

    void step(float dt, float walk, bool jump) {
        if (over) return;
        if (std::exchange(tripped, false)) throw taketurn::Error("nobody is there", TAKETURN_HERE);
        time += dt;
        player.x = std::clamp(player.x + walk * 260 * dt, 40.f, 600.f);
        if (player.y >= GROUND && jump) up = 640;
        up -= 1700 * dt;
        player.y = std::min(player.y - up * dt, GROUND);
        next -= dt;
        if (next <= 0) {
            next = static_cast<float>(gaps[static_cast<std::size_t>(sent++ % TO_WIN)]);
            spikes.push_back(1000);
        }
        for (float& x : spikes) x -= 380 * dt;
        while (!spikes.empty() && spikes.front() < -20) {
            spikes.erase(spikes.begin());
            passed++;
        }
        const bool hit = std::any_of(spikes.begin(), spikes.end(), [&](float x) { return std::abs(x - player.x) < 30 && player.y > GROUND - 40; });
        won = !hit && passed >= TO_WIN;
        over = hit || won;
    }

    taketurn::Json look() const {
        const auto ahead = std::find_if(spikes.begin(), spikes.end(), [&](float x) { return x > player.x - 40; });
        return {{"player", player}, {"spike", ahead == spikes.end() ? taketurn::Json() : *ahead - player.x}, {"passed", passed}, {"gaps", gaps},
                {"time", time}, {"over", over}, {"won", won}, {"killedBy", over && !won ? "spike" : taketurn::Json()}};
    }
};

int main(int argc, char** argv) {
    const bool dies = argc > 1 && std::string(argv[1]) == "--dies";
    Hop game(1);
    int loading = 0;

    taketurn::Endpoint agent;
    agent.name = "Hop";
    agent.about = {{"player", "z is the height on screen. 420 is the ground"},
                   {"spike", "How far away the next spike is. null when there is none"},
                   {"passed", "Spikes behind you. Eight win"}};
    agent.set_title = [](const std::string& title) { std::cout << "title: " << title << std::endl; };
    agent.state = [&] { return game.look(); };
    float own = 0;  // the walk, when the game takes "move" itself
    if (argc > 1 && std::string(argv[1]) == "own-move")
        agent.action("move", "Walk", {{"x", 0.0}}, [&](const taketurn::Json& args) { return own = args["x"].number<float>(), nullptr; });
    else
        agent.stick("move", "Walk. Holds until changed. 0 stops");
    agent.button("jump", "Jump, from the ground");
    agent.action("trip", "A mistake, for the test", {}, [&](const taketurn::Json&) { return game.tripped = true, nullptr; });
    agent.tool("reset", "Start again", {{"seed", 1}}, [&](const taketurn::Json& args) {
        if (++loading < 5) return taketurn::not_yet();  // as a game that loads its level over a few frames
        loading = 0;
        game = Hop(args["seed"].number<unsigned>());
        return taketurn::Json();
    });
    agent.start(argc, argv);

    for (auto next = std::chrono::steady_clock::now();; std::this_thread::sleep_until(next += std::chrono::microseconds(16667))) {
        agent.frame();
        const float walk = agent.axis("x") + own;
        const bool jump = agent.down("jump");
        if (dies) {
            game.step(1 / 60.f, walk, jump);
        } else {
            try {
                game.step(1 / 60.f, walk, jump);
            } catch (const taketurn::Error& error) {
                agent.crashed(error.what(), error.where);
            }
        }
    }
}
