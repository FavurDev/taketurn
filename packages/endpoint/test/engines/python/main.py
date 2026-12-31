"""Hop in Pygame. An error in the loop is caught and told, or it ends the program when "dies" is among the arguments.

    cd packages/host
    uv run python ../endpoint/test/engines/conform.py -- <python with pygame-ce> ../endpoint/test/engines/python/main.py
    uv run python ../endpoint/test/engines/conform.py --dies -- <the same python> ../endpoint/test/engines/python/main.py dies
"""

import os
import sys
import traceback
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")  # no window. SDL_VIDEODRIVER=windows shows one
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
sys.path.insert(0, str(Path(__file__).parents[3] / "python"))

import pygame  # noqa: E402

import taketurn_endpoint as taketurn  # noqa: E402
from hop import ABOUT, GROUND, Hop  # noqa: E402

pygame.init()
screen = pygame.display.set_mode((960, 540))
pygame.display.set_caption("Hop")
clock = pygame.time.Clock()
hop = Hop(1)
jumping = False


def see():
    return {"player": pygame.Vector2(hop.x, hop.z), **hop.see()}


def trip():
    """A mistake, for the test"""
    hop.tripped = True


def reset(seed: int = 1):
    """A new run. The same seed gives the same gaps"""
    global hop
    yield  # as a game that loads for some frames
    yield
    hop = Hop(seed)


taketurn.connect("Hop", see, version="1.0", about=ABOUT, tools={"reset": reset}, actions={
    "move": taketurn.stick(pygame.K_LEFT, pygame.K_RIGHT),
    "jump": taketurn.button(pygame.K_SPACE, "Jump, from the ground"),
    "trip": trip,
})


def draw():
    screen.fill("#141a22")
    pygame.draw.rect(screen, "#27303c", (0, GROUND + 24, 960, 120))
    pygame.draw.circle(screen, "#ff7a45" if hop.over and not hop.won else "#7df9a3", (hop.x, hop.z), 24)
    for x in hop.spikes:
        pygame.draw.polygon(screen, "#ff7a45", [(x - 20, GROUND + 24), (x, GROUND - 26), (x + 20, GROUND + 24)])
    pygame.display.flip()


running = True
while running:
    delta = min(clock.tick(60) / 1000, 0.05)
    for event in pygame.event.get():  # the jump comes by events, the walk by the keys that are down
        if event.type == pygame.QUIT:
            running = False
        elif event.type in (pygame.KEYDOWN, pygame.KEYUP) and event.key == pygame.K_SPACE:
            jumping = event.type == pygame.KEYDOWN
    keys = taketurn.pressed()
    try:
        hop.step(delta, keys[pygame.K_RIGHT] - keys[pygame.K_LEFT], jumping)
    except AttributeError as error:
        if "dies" in sys.argv:
            raise
        traceback.print_exc()
        taketurn.crashed(error)
    draw()
    taketurn.frame()
pygame.quit()
