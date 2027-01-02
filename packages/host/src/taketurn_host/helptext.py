"""`taketurn-host help rules`: how rules work, for an agent that has no internet. The page for people says the same:
https://taketurn.favur.dev/docs/scripts.md. A test compares the two."""

SEEDS = "A seed repeats the luck, not the run. Play each one twice."
MORE = "A rule's sentence has 45 characters at most. All about rules: taketurn-host help rules"

RULES = """A script is a plain Python file, taketurn/script.py. It is a list of rules: a sentence, and a few lines under it.

    from taketurn_host import *

    @rule("When a shot comes close, dash away from it")
    def dodge(s):
        shot = nearest(s.player, s.shots)
        if shot and dist(s.player, shot) < 3:
            return do.move(away(s.player, shot)), do.dash()

HOW RULES RUN
- The host runs every rule, from top to bottom, 120 times a second. The game does not wait.
- Each action goes to the first rule that asks for it. A rule further down still runs, and can do anything the ones above did not ask for.
- A rule returns one action, several actions with commas between them, or nothing.
- The sentence is what you read on screen. It has a limit of 45 characters, and a longer one does not load.
- first=True moves a rule to the top. every=3 lets it act at most once in 3 seconds.
- move stops when no rule asks for it. The move of a rule with every holds until its next turn.
- For two keys, one after the other: return do.jump(), after(0.2, do.slide())
- late=0.3 lets a rule act 0.3 seconds after it sees something, and miss=0.2 lets it miss one time in five, as a person does.
- A variable of your own lasts for one attempt. Every rule runs each time, so let only one rule write each variable.
- A rule has 20 milliseconds to finish. Leave out waits, files and network calls.

WHAT A RULE SEES
s is the game's state: s.player.health, s.shots[0].x. describe says what each value means. A rule cannot change it.

HELPERS (x and z are the floor. In a 2D game z is down the screen)
{helpers}

BEFORE YOU PLAY, AND AFTER
taketurn-host try                                    does the script load, and are its names right? No game needed
taketurn-host try --attempt 12 --from 51 --to 53     what these rules would do in a saved attempt, and each mistake
taketurn-host run --seeds 1-5                        five fights and a table. Two scripts: run a.py b.py --seeds 1-5
taketurn-host run --set bank_at=5                    play with another number for bank_at = 3 at the top of the script
taketurn-host attempts --timeline                    what happened in the last attempt, a line for each rule, key and loss
{seeds}

More, with pictures: https://taketurn.favur.dev/docs/scripts.md"""

HELPERS = {
    "dist(a, b)": "the distance between two things",
    "nearest(a, items)": "the closest item, or None",
    "count_near(a, items, r)": "how many items are within r",
    "toward(a, b)": "the direction from a to b, for do.move",
    "away(a, b)": "the opposite direction",
    "around(a, b, keep, way=1)": "circle b at the distance keep. way=-1 turns the other way",
    "safest(a, threats, r=6, step=2, ahead=0, free=None)": "the direction with the most room. ahead=0.5 for things that fly, free for walls",
    "spot(x, z)": "a fixed place",
    "before(thing, seconds=0.1)": "what a part of the state was a moment ago: before(s.player).health",
    "speed(thing, seconds=0.1)": "how fast it goes, a second: speed(shot).x",
    "still_for(thing, within=None)": "how many seconds it has stayed on one spot: still_for(s.player) > 1",
    "after(seconds, action)": "the same action, but later",
    "log(*words)": "a line in the host's window and in the timeline",
}


KEYS = """Which key does what, in taketurn.json. With real keys (taketurn-host acts keys) the host presses these. With the
game's own controls (acts driver) it presses none, and the window and the videos still show them as they light up.

  "keys": {
    "move": { "axes": { "x": ["a", "d"], "z": ["w", "s"] } },
    "jump": { "button": "space", "hold": 0.2 }
  }

axes      two keys for each direction: the one that goes down in value, then the one that goes up
button    one key, pressed and let go
hold      seconds it stays down. With true, the action's own "seconds" decides
A key is one letter, one digit, or one of these names: left right up down space enter escape esc shift tab backspace
delete ctrl control alt. One action has one key, also when your game takes two for it."""


def keys() -> str:
    return KEYS


def rules() -> str:
    helpers = "\n".join(f"{name:52} {what}" for name, what in HELPERS.items())
    return RULES.format(helpers=helpers, seeds=SEEDS)
