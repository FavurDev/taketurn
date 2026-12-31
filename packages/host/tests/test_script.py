"""The script language: docs-site/docs/scripts.md and design/04-scripts.md. No game here, only states."""

import math
import time

import pytest

from taketurn_host import around, away, count_near, dist, nearest, safest, spot, toward
from taketurn_host.engine import _said
from taketurn_host.keys import screen
from taketurn_host.script import Past, ScriptError, arguments, check, deciding, load, run_rule, seeing, turn, with_values

NAMES = "from taketurn_host import *\n"
ACTIONS = {"move": {"args": {"x": {}, "z": {}}}, "dash": {"args": {}}, "strike": {"args": {}}}


def state(**changed):
    boss = {"x": 0, "z": 0, "hitsIn": 9, "inDanger": False, "aim": {"x": 9, "z": 9}, "open": False,
            "weak": {"x": 0, "z": 1}}
    player = {"x": 10, "z": 0, "health": 80, "dashReady": True}
    for key, value in changed.items():
        (player if key in player else boss)[key] = value
    return {"player": player, "boss": boss, "packs": [{"x": 10, "z": 5}], "near": {"3m": 2}, "items": [1, 2]}


def one_rule(body, sentence="A rule", more=""):
    return load(f"{NAMES}{more}\n@rule({sentence!r})\ndef r(s):\n    {body}\n", "script.py").rules[0]


def ask(body, **changed):
    return run_rule(one_rule(body), state(**changed), "script.py")


@pytest.mark.parametrize("code, words", [
    ('@rule("x" * 52)\ndef r(s): pass', "Line 2: This sentence has 52 characters. The limit is 45."),
    ("@rule\ndef r(s): pass", "Line 2: A rule starts with its sentence"),
    ('@rule("A")\ndef a(s): pass\n@rule("A")\ndef b(s): pass', 'Two rules say "A"'),
    ("def r(:", "Line 2: invalid syntax"),
    ("import nothing_like_this", "No module named"),
    ("exit()", ""),
])
def test_a_script_with_a_mistake_says_which(code, words):
    with pytest.raises(ScriptError) as error:
        load(NAMES + code, "script.py")
    assert words in str(error.value)


@pytest.mark.parametrize("body, words", [
    ("return s.player.hp", 'Line 5: player has no "hp". It has: x, z, health, dashReady'),
    ("return s.foe", 'The state has no "foe"'),
    ("s.player.x = 3", "State cannot be changed"),
    ("return 5", "A rule returns actions"),
    ("return do.move(toward(s.player, None))", "This needs a place with x and z"),
    ("return do.fly()", 'This game has no action "fly". It has: move, dash, strike.'),
    ("return do.dash(3)", "dash got too much"),
    ("return do.move(x=1, y=2)", 'move has no "y". It takes: x, z.'),
])
def test_a_rule_with_a_mistake_says_which(body, words):
    one = one_rule(body)
    with pytest.raises(ScriptError) as error:
        for action in run_rule(one, state(), "script.py")[0]:
            arguments(action, ACTIONS, one)
    assert words in str(error.value)
    assert _said(error.value).startswith('In "A rule": ')


def test_order_first_and_every():
    script = load(f'{NAMES}@rule("a")\ndef a(s): pass\n@rule("b", first=True, every=2)\ndef b(s): pass', "x")
    assert [(one.text, one.every) for one in script.rules] == [("b", 2), ("a", 0)]


def test_reading_state():
    assert ask('return do.move(s.near["3m"], s.items[1])')[0][0].given == (2, 2)
    reads = ask("return do.dash() if s.boss.open or s.packs and s.packs[0].x > 3 and dist(s.player, s.boss) else None")[1]
    assert reads == {"boss.open": False, "packs": 1, "packs.0.x": 10}, "helpers' own reads do not count"
    assert ask("s.packs.clear()\n    return do.move(len(s.packs), 0)")[0][0].given == (1, 0), "a list is a copy"


def test_the_deciding_value():
    assert deciding({"a": 1, "b": 2}, {"a": 1, "b": 3}) == {"name": "b", "was": 3, "now": 2}
    assert deciding({"a": 1, "b": 2}, {"a": 1, "b": 2}) == {"name": "a", "was": 1, "now": 1}
    assert deciding({}, {}) is None


def test_helpers():
    me, there = spot(0, 0), spot(3, 4)
    assert dist(me, there) == 5 and toward(me, there) == (0.6, 0.8) and away(me, there) == (-0.6, -0.8)
    assert toward(me, me) == (0, 0) and away(me, me) == (1, 0)
    with seeing(spot(0, -1), print):
        assert away(me, me) == (0, -1), "the last way he moved"
    assert nearest(me, [there, spot(1, 0)]) == (1, 0) and nearest(me, []) is None
    assert count_near(me, [there, spot(1, 0)], 5) == 2
    assert safest(me, []) == (0, 0) and safest(me, [spot(9, 0)]) == (0, 0)
    assert safest(me, [spot(1, 0)]) == pytest.approx((-1, 0))


@pytest.mark.parametrize("way", [1, -1])
def test_around_keeps_its_distance(way):
    x, z = 20.0, 0.0
    turned = 0.0
    for _ in range(600):
        go = around(spot(x, z), spot(0, 0), 13, way)
        assert math.hypot(*go) == pytest.approx(1)
        was = math.atan2(z, x)
        x, z = x + go.x * 0.1, z + go.z * 0.1
        turned += (math.atan2(z, x) - was + math.pi) % (2 * math.pi) - math.pi
    assert math.hypot(x, z) == pytest.approx(13, abs=0.2)
    assert turned * way > 1
    with seeing(spot(0, -way), print):
        assert around(spot(13, 0), spot(0, 0), 13, 0) == pytest.approx((0, -way), abs=1e-6), "way=0 goes on"


def test_the_turn_for_the_camera_undoes_the_games_own():
    for yaw in (0, 0.7, 2, -3):
        v = screen(0.6, -0.8, yaw)
        world = v["x"] * math.cos(yaw) + v["z"] * math.sin(yaw), v["z"] * math.cos(yaw) - v["x"] * math.sin(yaw)
        assert world == pytest.approx((0.6, -0.8))


@pytest.mark.flaky(reruns=3)
@pytest.mark.exact
def test_a_check_stops_a_script_that_never_ends():
    for code in ("while True: pass", '@rule("a")\ndef a(s):\n    while True: pass'):
        began = time.monotonic()
        with pytest.raises(ScriptError, match="took over 0.2 s"):
            check(NAMES + code, "script.py", state(), ACTIONS, None, 0.2)
        assert time.monotonic() - began < 1.5


# What was before, and what comes later


def play_rules(code, states, step=0.1):
    """The rules on one state after the other. Answers what was done at each: {t: [names]}."""
    script, past, did = load(NAMES + code, "script.py"), Past(), {}
    for i, one in enumerate(states):
        t = round(i * step, 3)
        past.see(t, one)

        def run(rule, one=one):
            with seeing(None, print, past):
                return run_rule(rule, one, "script.py")

        def fails(_, error):
            raise error

        used, _ = turn(script.rules, ACTIONS, t, t, lambda rule, t=t: t - rule.last + 1e-6, run, None, lambda *_: None, fails)
        did[t] = sorted(used)
    return did


def one_at(x, health=80, shots=()):
    return {"player": {"x": x, "z": 0, "health": health}, "shots": list(shots)}


def test_before_and_speed():
    states = [one_at(0), one_at(1, 70), one_at(2, 70)]
    assert play_rules("@rule('Hurt')\ndef a(s):\n    if s.player.health < before(s.player).health: return do.dash()", states) == {
        0: [], 0.1: ["dash"], 0.2: []}
    assert play_rules("@rule('Fast')\ndef a(s):\n    if speed(s.player).x > 9.9 and before(s).player.x < s.player.x: return do.dash()",
                      states) == {0: [], 0.1: ["dash"], 0.2: ["dash"]}
    # The first shot is gone, so the others moved up. Each keeps its own speed, and a new one has none
    shots = [[{"x": 0, "z": 5}, {"x": 10, "z": 0}, {"x": 0, "z": 40}], [{"x": 9, "z": 0}, {"x": 0, "z": 42}, {"x": 90, "z": 90}]]
    code = "@rule('Look')\ndef a(s):\n    v = [speed(one) for one in s.shots]\n    if s.player.x: return do.move(v[0].x, v[1].z), "
    assert play_rules(code + "do.dash() if v[2].x == v[2].z == 0 else None",
                      [one_at(0, shots=shots[0]), one_at(1, shots=shots[1])])[0.1] == ["dash", "move"]
    ids = [[{"id": 1, "x": 0, "z": 0}, {"id": 2, "x": 5, "z": 0}], [{"id": 2, "x": 1, "z": 0}]]
    assert play_rules("@rule('Id')\ndef a(s):\n    if s.shots and speed(s.shots[0]).x < -39: return do.dash()",
                      [one_at(0, shots=ids[0]), one_at(0, shots=ids[1])])[0.1] == ["dash"]


def test_before_needs_a_part_of_the_state():
    with pytest.raises(ScriptError, match=r"before needs a part of the state, such as s.player. It got 80"):
        ask("return before(s.player.health)")
    with pytest.raises(ScriptError, match="looks back 1 second at most"):
        ask("return before(s.player, 5)")
    assert ask("return do.move(before(s.player).x, speed(s.player).x)")[0][0].given == (10, 0), "with nothing before, it is now"


def test_still_for():
    code = "@rule('Stuck')\ndef a(s):\n    if still_for(s.player) >= 0.5: return do.dash()"
    did = play_rules(code, [one_at(n) for n in range(6)] + [one_at(5 + n % 2 / 10) for n in range(8)])
    assert not any(did[t] for t in did if t < 0.9) and did[1.3] == ["dash"]
    code = "@rule('Same')\ndef a(s):\n    if still_for(s.boss) >= 0.3: return do.dash()"
    did = play_rules(code, [{"boss": {"open": n > 2}} for n in range(8)])
    assert [t for t in did if did[t]] == [0.6, 0.7], "a thing with no place: since when it is the same"
    with pytest.raises(ScriptError, match="not one of a list"):
        play_rules("@rule('No')\ndef a(s): return still_for(s.shots[0])", [one_at(0, shots=[{"x": 1, "z": 1}])])


def test_after_does_two_keys_one_after_the_other():
    code = "@rule('Jump')\ndef a(s):\n    if s.player.x in (1, 2): return do.dash(), after(0.3, do.strike())"
    did = play_rules(code, [one_at(n) for n in range(8)])
    assert [t for t in did if "dash" in did[t]] == [0.1, 0.2] and [t for t in did if "strike" in did[t]] == [0.4], "one waits already"
    did = play_rules(code.replace("'Jump'", "'Jump', every=5"), [one_at(n) for n in range(8)])
    assert [t for t in did if "strike" in did[t]] == [0.4], "also while the rule rests"
    with pytest.raises(ScriptError, match="after takes seconds and an action"):
        ask("return after(0.2, 3)")


def test_late_and_miss():
    code = "@rule('Hop', late=0.3)\ndef a(s):\n    if 1 < s.player.x < 4: return do.dash()"
    did = play_rules(code, [one_at(n) for n in range(9)])
    assert [t for t in did if did[t]] == [0.5, 0.6]
    code = "@rule('Hop', miss=0.2)\ndef a(s):\n    if s.player.x % 2: return do.dash()"
    did = sum(bool(names) for names in play_rules(code, [one_at(n) for n in range(4000)]).values())
    assert 1500 < did < 1700, "one in five of 2000"
    did = sum(bool(names) for names in play_rules(code.replace("miss=0.2", "miss=0.2, every=0.2").replace("if s.player.x % 2", "if True"),
                                                  [one_at(n) for n in range(4000)]).values())
    assert 1500 < did < 1700, "each turn of a rule with every is one chance"
    walk = play_rules("@rule('Walk', miss=0.5)\ndef a(s): return do.move(1, 0)", [one_at(n) for n in range(600)])
    assert 100 < sum(bool(names) for names in walk.values()) < 500, "a rule that always asks gets a new chance"
    for wrong in ("late=-1", "miss=1", "miss=20"):
        with pytest.raises(ScriptError, match="one time in five"):
            load(f"{NAMES}@rule('a', {wrong})\ndef a(s): pass", "script.py")


def test_safest_with_things_that_fly_and_walls():
    me = {"x": 0, "z": 0}
    states = [{"player": me, "shots": [{"x": -5 + n, "z": 0.5}]} for n in range(2)]  # 10 a second, past him, just over his head
    past = Past()
    script = load(NAMES + "@rule('a')\ndef a(s): return do.move(safest(s.player, s.shots, ahead=0.5, step=2))", "script.py")
    for i, one in enumerate(states):
        past.see(i / 10, one)
    with seeing(None, print, past):
        way = run_rule(script.rules[0], states[1], "script.py")[0][0].given[0]
    assert way.z < -0.9, "out of its way, and not on ahead of it"
    assert safest(me, [spot(1, 0)], free=lambda p: p.x > -1).x > -0.5, "a wall behind him"
    assert safest(me, [spot(1, 0)], free=lambda p: False) == pytest.approx((-1, 0)), "walls on all sides count for nothing"
    assert safest(me, [spot(90, 0)], r=200, step=60) == pytest.approx((-1, 0)), "a game that counts in pixels"


def test_a_name_of_the_script_wins():
    code = ("speed = 3\ndef before(x): return x\ndef after(a, b): return do.dash()\nstill_for = 0.5\n"
            "@rule('Own')\ndef a(s):\n    if before(speed) == 3 and still_for == 0.5: return after(1, 2)")
    assert play_rules(code, [one_at(0)]) == {0: ["dash"]}


def test_a_key_error_says_what_it_is():
    with pytest.raises(ScriptError) as error:
        ask("return {}['go']")
    assert (error.value.words, error.value.type) == ("KeyError: 'go'", "KeyError")


def test_values_at_the_top_of_a_script():
    source = "A = 3  # é\nB: int = 4\nC = (1,\n     2)\ndef f():\n    A = 9\n"
    assert with_values(source, {"A": -1.5, "C": "x"}, "s.py") == "A = -1.5  # é\nB: int = 4\nC = 'x'\ndef f():\n    A = 9\n"
    assert with_values(source, {}, "s.py") == source and with_values("def (", {"A": 1}, "s.py") == "def ("
    with pytest.raises(ScriptError, match='s.py has no "D" at the top. It has: A, B, C.'):
        with_values(source, {"D": 1}, "s.py")


@pytest.mark.exact
def test_speed_of_a_hundred_shots_fits_in_a_tick():
    past = Past()
    states = [{"shots": [{"x": n % 10 * 3 + step, "z": n // 10 * 3} for n in range(100)]} for step in range(2)]
    for step, one in enumerate(states):
        past.see(step / 10, one)
    script = load(NAMES + "@rule('a')\ndef a(s):\n    if all(9.9 < speed(one).x < 10.1 for one in s.shots): return do.dash()", "script.py")
    took = []
    for _ in range(50):  # the best of many is the time it takes. The others are what else the PC did meanwhile
        past.places.clear()
        began = time.perf_counter()
        with seeing(None, print, past):
            assert run_rule(script.rules[0], states[1], "script.py")[0], "each shot keeps its own speed"
        took.append(time.perf_counter() - began)
    assert min(took) < 0.008
