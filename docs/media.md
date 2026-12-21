# Media export (`taketurn.media`)

`taketurn.media` exports recorded TakeTurn run packages into animated WebP files
with a matching poster PNG and JSON sidecar. Planning, presets, and caption
resolution are stdlib-only; Pillow is imported lazily only during encoding.

## Installing the media extra

Install the optional `media` extra to enable animated WebP encoding:

```bash
pip install "taketurn[media]"
```

Pillow is required only when encoding images. Importing `taketurn.media`,
inspecting presets, and planning frame schedules work without Pillow installed.

## `export_animation`

Export one or more recorded runs through the public `RunsFacade`:

```python
export = turn.runs.export_animation(
    run_ids,
    *,
    preset="social",
    labels=None,
    pacing=None,
    captions=None,
    stop_reason=None,
    output_dir=None,
)
```

### Parameters

- `run_ids`: Sequence of recorded run IDs to export in order.
- `preset`: Named preset (`"social"` or `"github"`), or an `ExportPreset` instance. Default: `"social"`.
- `labels`: Optional glob or label filter selecting which captured frames to include.
- `pacing`: Optional `PacingPolicy` overriding default frame timing.
- `captions`: Optional path to a `frames.jsonl` file or label-to-caption mapping.
- `stop_reason`: Optional stop-reason string rendered on the final card when a run halted early.
- `output_dir`: Optional destination directory inside the configured storage root. Defaults to `<storage_root>/runs/<first_run_id>/exports`.

### Return value (`AnimationExport`)

`export_animation` returns an `AnimationExport` value with:

| Field | Type | Description |
| --- | --- | --- |
| `webp_path` | `Path` | Path to the written animated WebP file. |
| `poster_path` | `Path` | Path to the written poster PNG still. |
| `sidecar_path` | `Path` | Path to the JSON metadata sidecar. |
| `bytes` | `int` | Final encoded WebP size in bytes. |
| `frames` | `int` | Number of frames included in the animation. |
| `quality` | `int` | WebP quality level selected from the quality ladder. |

## Presets

| Preset | Size budget | Dimensions | Quality ladder | Decimation steps |
| --- | --- | --- | --- | --- |
| `github` | 5 MiB (5,242,880 bytes) | 700x800 | 90, 85, 80, 75 | 2, 3, 4 |
| `social` | 15 MiB (15,728,640 bytes) | 700x800 | 90, 85, 80, 75 | 2, 3, 4 |

The encoder walks the quality ladder from highest to lowest and, if the output
still exceeds the preset budget, applies frame decimation (steps 2, 3, 4) before
failing atomically with `TT-163`.

## Errors

All media export errors inherit from `AnimationExportError` (`TT-160`):

| Code | Exception | Trigger |
| --- | --- | --- |
| `TT-160` | `AnimationExportError` | Base class for animation export failures. |
| `TT-161` | `MediaDependencyMissingError` | Pillow is not installed (`pip install "taketurn[media]"`). |
| `TT-162` | `AnimationInputError` | Invalid run ID, missing screenshots, unknown preset, or invalid labels/captions. |
| `TT-163` | `AnimationSizeBudgetError` | Encoded WebP cannot fit within the preset byte budget after quality ladder and decimation. |
| `TT-164` | `AnimationOutputError` | Output path escapes storage containment or atomic file write fails. |

## Command line

Export recorded runs directly from the CLI:

```bash
python -m taketurn runs export <run_id> [<run_id> ...] \
  --preset github|social \
  --labels GLOB \
  --captions FILE \
  --stop-reason TEXT \
  --out DIR \
  --storage-root PATH \
  --verbose
```

On success, stdout prints a single machine-readable summary line:

```text
EXPORT=<webp> POSTER=<png> SIDECAR=<json> BYTES=<n> FRAMES=<n> QUALITY=<n>
```

### Exit codes

- `0`: Export succeeded.
- `1`: Export failed with a `TT-160`..`TT-164` error.
- `2`: CLI usage or argument error.
