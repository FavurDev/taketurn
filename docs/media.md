# Media export (`tt.runs`)

Turn screenshots from a [recorded run](runs.md) into an animated WebP,
a still PNG and a JSON file describing the export. Use `export_mp4` for
H.264 video or to compare two runs side by side.

**Already have a run ID?** Skip to [export a saved run](#export-a-saved-run).
Use the same storage root that recorded the run. The
[headless replay quickstart](../README.md#quickstart) records no screenshots.

On a Selkies Wayland desktop TakeTurn can also [film a sequence as it runs](platform.md#record-a-sequence-as-h264).

## Install the media extra

Use Python 3.13+ and install Pillow with `python -m pip install ".[media]"`
from a TakeTurn checkout. From PyPI, use
`python -m pip install "taketurn[media]"`. MP4 also needs FFmpeg with
`libx264` on your `PATH`. Use `ffprobe` to inspect the resulting video.

## Export three frames without a display

Run this script from a writable directory. It uses an in-memory target
that writes a different solid color for each screenshot request. It
creates a real run under `.taketurn-media` without capturing a desktop.

```python
from pathlib import Path

from PIL import Image
from taketurn import TakeTurn


class ColorTarget:
    def __init__(self, root):
        self.root = root

    def target_key(self):
        return "colors"

    def required_capabilities(self):
        return frozenset()

    async def execute(self, op, payload):
        if op != "observe":
            raise ValueError(op)
        ref = payload["image_ref"]
        path = self.root / ref
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (320, 180), payload["label"]).save(path)
        return {"image_ref": ref}

    async def release(self):
        pass


root = Path(".taketurn-media")
tt = TakeTurn(storage_root=root)
try:
    with tt.open(ColorTarget(root)) as session:
        sequence = session.interact()
        for color in ("coral", "gold", "teal"):
            sequence.observe.screenshot(label=color)
        result = session.execute(sequence.run())
        assert result.status == "completed"

    export = tt.runs.export_animation(result.run_id, preset="github")
    assert export.frames == 3
    print(result.run_id, export.frames)
    for path in (export.webp_path, export.poster_path, export.sidecar_path):
        assert path.stat().st_size > 0
        print(path)
finally:
    tt.shutdown()
```

The first line contains a new run ID followed by `3`. The next three
lines point to files under `.taketurn-media/runs/<run_id>/exports/`.

| File | What to check |
|---|---|
| `animation.webp` | The frames change from coral to gold to teal. |
| `animation-poster.png` | The still shows the last retained frame. |
| `animation-sidecar.json` | `frames` is `3`. The `labels` array contains the three colors in order. |

A desktop session writes the PNGs for you. Record several distinct
`sequence.observe.screenshot(label=...)` steps, with app actions between
them, and retain the resulting run. Check screenshots and captions for
sensitive data before sharing the files.

## Export a saved run

Run these commands from the same directory as the example. Replace
`RUN_ID` with the printed ID and use your own storage root if different.

**Animated WebP** with a poster and sidecar

```sh
python -m taketurn runs export RUN_ID --storage-root .taketurn-media --preset github
```

The [CLI](../src/taketurn/cli.py) prints a one-line summary with
`EXPORT`, `POSTER`, `SIDECAR`, `BYTES`, `FRAMES` and `QUALITY`.

**MP4** with the `x` preset

```sh
python -m taketurn runs export RUN_ID --storage-root .taketurn-media --format mp4 --preset x
```

The MP4 summary includes `EXPORT`, `BYTES`, `FRAMES`, `FPS` and `BITRATE`.
For side-by-side video, pass two run IDs in left-to-right order and add
`--layout side-by-side`. Each run needs at least one matching screenshot.
If one side has fewer frames, its final frame repeats.

The CLI defaults to the `.taketurn` directory in the current working
directory. `--out` takes a directory for WebP or a file path for MP4.
The exit code is `0` on success, `1` for a media error and `2` for invalid
command syntax.

## Python options

Both [export methods](../src/taketurn/facades/runs_facade.py) accept
`run_ids` as a single string or a sequence of strings. A single video or
animation follows the order of the supplied runs and their screenshot steps.

| Argument | Effect |
|---|---|
| `preset` | `export_animation` defaults to `"social"`. `export_mp4` defaults to `"x"`. |
| `labels` | Keep labels matching a case-sensitive glob such as `"move-*"`. The CLI equivalent is `--labels`. |
| `pacing` | Supply a [`PacingPolicy`](../src/taketurn/media/plan.py) to control display durations. Playback timing is independent of recorded waits. |
| `captions` | Pass a dictionary keyed by label or a [JSON Lines file](../src/taketurn/media/caption.py). Missing captions fall back to frame labels. Use `--captions` for a file. |
| `stop_reason` | WebP only. Add a reason to the final frame with `--stop-reason` on the CLI. |
| `output_dir` | WebP only. Choose a directory inside the storage root. The default is `runs/<first_run_id>/exports/`. |
| `layout` | MP4 only. Choose `"single"` or `"side-by-side"`. |
| `output_path` | MP4 only. Set the output file. The default is `runs/<first_run_id>/exports/animation.mp4` under the storage root. |

[`AnimationExport`](../src/taketurn/media/encode_webp.py) returns
`webp_path`, `poster_path`, `sidecar_path`, `bytes`, `frames` and `quality`.
[`Mp4Export`](../src/taketurn/media/encode_mp4.py) includes `mp4_path`,
`bytes`, `frames`, `fps` and `bitrate_kbps`.

## Presets

| Name | Format | Budget | Dimensions |
|---|---|---|---|
| `github` | WebP | 5 MiB | 700 × 800 |
| `social` | WebP | 15 MiB | 700 × 800 |
| `x` | H.264 MP4 | 15 MiB | Up to 1280 × 1024 |

The [WebP encoder](../src/taketurn/media/encode_webp.py) tries quality
levels 90, 85, 80 and 75 before thinning frames at intervals of 2, 3 and 4.
Compare `planned_frames` and `frames` in the sidecar. For MP4, the
[preset logic](../src/taketurn/media/presets.py) reduces the bitrate and
frame rate to fit the size budget.

## Errors

| Code | Exception | What to check |
|---|---|---|
| `TT-160` | `AnimationExportError` | Base class for [media errors](../src/taketurn/errors.py). Inspect the message and reason. |
| `TT-161` | `MediaDependencyMissingError` | Check Pillow and, for MP4, whether `ffmpeg` is on `PATH`. |
| `TT-162` | `AnimationInputError` | Verify the run ID, storage root, screenshot files, label filter, captions and preset. |
| `TT-163` | `AnimationSizeBudgetError` | Reduce the number of frames or choose a larger budget. |
| `TT-164` | `AnimationOutputError` | Verify output permissions and WebP directory containment. For duration errors, try several distinct frames. For MP4, check the FFmpeg diagnostic. |
