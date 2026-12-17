"""Clip 01: uninstrumented black-box play with pixel-diff board assertion (Phase 4 Sprint 2 Task 6).

Launches the 2048 game in plain (uninstrumented) mode, attaches to the
``Favur 2048`` window by title, executes physical arrow keys inside a
captured TakeTurn interaction, captures before/after observations, crops
both to the board region via ``turn.observe.crop``, and asserts a measured
pixel difference of the board crops.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from io import BytesIO
from typing import Any

from PIL import Image, ImageChops

from harness import (
    LABEL_FINAL,
    LABEL_START,
    GameProcess,
    LaunchMode,
    attach_game,
    bounded_teardown,
    ensure_game_env,
    label_move,
    launch_game,
    load_config,
    parse_args,
    run_script,
)

SCRIPT_NAME: str = "clip_01_blackbox"
CLIP_ID: str = "01"
DEFAULT_SEED: int = 42

# Copied from demos/2048game/src/game/palette.py logical layout
# (WINDOW_WIDTH=700, WINDOW_HEIGHT=800, GRID_ORIGIN_X=87, GRID_ORIGIN_Y=120,
# 4 * 120 px tiles + 5 * 15 px gutters = 555 px); never imported from game code.
LOGICAL_WINDOW_WIDTH: int = 700
LOGICAL_WINDOW_HEIGHT: int = 800
BOARD_ORIGIN_X: int = 87
BOARD_ORIGIN_Y: int = 120
BOARD_SIZE: int = 555

MOVE_DIRECTIONS: tuple[str, ...] = ("left", "down", "right", "up")
MOVE_AFTER_MS: int = 200
FINAL_HOLD_MS: int = 1500
MIN_CHANGED_RATIO: float = 0.01


def _board_region(observation: Any) -> dict[str, int]:
    """Compute the 4x4 board crop rectangle in client pixels, DPI-scaled.

    Args:
        observation: Observation returned by ``turn.observe.capture``.

    Returns:
        Mapping with integer ``x``, ``y``, ``width``, and ``height`` keys.
    """
    bounds = getattr(observation, "client_bounds", None)
    width = 0
    height = 0
    if isinstance(bounds, Mapping):
        width = int(bounds.get("width", 0) or 0)
        height = int(bounds.get("height", 0) or 0)
    elif bounds is not None:
        width = int(getattr(bounds, "width", 0) or 0)
        height = int(getattr(bounds, "height", 0) or 0)

    if width > 0 and height > 0:
        sx = width / LOGICAL_WINDOW_WIDTH
        sy = height / LOGICAL_WINDOW_HEIGHT
    else:
        sx = 1.0
        sy = 1.0

    return {
        "x": round(BOARD_ORIGIN_X * sx),
        "y": round(BOARD_ORIGIN_Y * sy),
        "width": round(BOARD_SIZE * sx),
        "height": round(BOARD_SIZE * sy),
    }


def _decode_png(observation: Any) -> Image.Image:
    """Decode inline PNG bytes from a TakeTurn Observation into an RGB image.

    Args:
        observation: Observation carrying ``image_bytes``.

    Returns:
        Decoded Pillow RGB image.

    Raises:
        ValueError: If ``observation.image_bytes`` is missing or empty.
    """
    data = getattr(observation, "image_bytes", None)
    if not data:
        raise ValueError("Observation has no inline image bytes.")
    with Image.open(BytesIO(data)) as img:
        img.load()
        return img.convert("RGB")


def _changed_ratio(
    before_img: Image.Image,
    after_img: Image.Image,
    region: Mapping[str, int] | None = None,
) -> float:
    """Measure the fraction of pixels that changed between two board images.

    If ``region`` is supplied and either image is not already region-sized
    (``size != (width, height)``), both images are cropped to ``region``
    first; already-cropped images from ``turn.observe.crop`` are diffed
    directly.

    Args:
        before_img: Pre-interaction RGB image.
        after_img: Post-interaction RGB image.
        region: Optional ``{"x", "y", "width", "height"}`` crop mapping.

    Returns:
        Fraction of differing pixels in ``[0.0, 1.0]``.

    Raises:
        ValueError: If the before and after crop dimensions do not match.
    """
    before_crop = before_img
    after_crop = after_img
    if region is not None:
        target_size = (int(region["width"]), int(region["height"]))
        if before_img.size != target_size or after_img.size != target_size:
            box = (
                int(region["x"]),
                int(region["y"]),
                int(region["x"]) + int(region["width"]),
                int(region["y"]) + int(region["height"]),
            )
            before_crop = before_img.crop(box)
            after_crop = after_img.crop(box)

    if before_crop.size != after_crop.size:
        raise ValueError(
            f"Crop size mismatch: {before_crop.size} vs {after_crop.size}"
        )

    total = before_crop.size[0] * before_crop.size[1]
    if total == 0:
        return 0.0

    diff = ImageChops.difference(before_crop, after_crop).convert("L")
    changed = total - diff.histogram()[0]
    return changed / total


def main(argv: Sequence[str] | None = None) -> None:
    """Run Clip 01 (uninstrumented black-box play + pixel-diff assertion).

    Exits the process via ``run_script`` with code 0 on pass, 1 on assertion
    failure, or 2 on setup/unhandled error.

    Args:
        argv: Optional CLI argument sequence; defaults to ``sys.argv[1:]``.
    """
    args = parse_args(argv)
    config = load_config(platform=args.platform)
    ensure_game_env(config)
    seed = args.seed if args.seed is not None else DEFAULT_SEED

    with run_script(
        SCRIPT_NAME,
        CLIP_ID,
        config,
        force_failure=args.force_failure,
        debug=args.debug,
    ) as ctx:
        turn = ctx.turn
        sessions: list[str] = []
        games: list[GameProcess] = []
        try:
            with launch_game(config, LaunchMode.PLAIN, seed=seed) as proc:
                games.append(proc)
                window_sid = attach_game(turn, proc)
                sessions.append(window_sid)
                turn.window.focus(window_sid)

                # Before capture (plain mode: no instrumentation anywhere in this script).
                ctx.record_step(LABEL_START)
                before_obs = turn.observe.capture(window_sid, label=LABEL_START)
                region = _board_region(before_obs)
                before_crop_obs = turn.observe.crop(window_sid, before_obs, region)

                # Captured interaction with physical arrow keys.
                builder = turn.interact(
                    window_sid,
                    recording=ctx.recording_policy,
                    evidence=ctx.evidence_policy,
                )
                builder.observe.screenshot(label=LABEL_START)
                for index, direction in enumerate(MOVE_DIRECTIONS, start=1):
                    move_label = label_move(index)
                    ctx.record_step(move_label)
                    builder.window.key(
                        direction,
                        after_ms=MOVE_AFTER_MS,
                        label=move_label,
                    )
                ctx.record_step(LABEL_FINAL)
                builder.observe.screenshot(label=LABEL_FINAL)
                builder.wait(FINAL_HOLD_MS)
                interaction = builder.run()
                result = turn.execute(interaction)
                ctx.set_run(result)

                # After capture and board-region crop, then measured pixel-diff assertion.
                after_obs = turn.observe.capture(window_sid, label=LABEL_FINAL)
                after_crop_obs = turn.observe.crop(window_sid, after_obs, region)
                before_img = _decode_png(before_crop_obs)
                after_img = _decode_png(after_crop_obs)
                ratio = _changed_ratio(before_img, after_img, region)
                if ratio < MIN_CHANGED_RATIO:
                    ctx.fail(
                        "Board region did not change after physical arrow moves: "
                        f"changed_pixel_ratio={ratio:.6f} < {MIN_CHANGED_RATIO} "
                        f"(region={region}, before_obs={before_obs.observation_id}, "
                        f"after_obs={after_obs.observation_id})"
                    )
                    return
        finally:
            bounded_teardown(turn, sessions, games)


if __name__ == "__main__":
    main()
