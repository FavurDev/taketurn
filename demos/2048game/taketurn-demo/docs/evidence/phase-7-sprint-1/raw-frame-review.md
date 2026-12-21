# Phase 7 Sprint 1 — Raw Frame Review (`clips/raw/clip-NN/frames/`)

Reviewed with `analyze_image` (`google/gemini-3.8-flash`) using prompt:
`"Describe the 2048 game window content: is a 4x4 board visible with tiles? Is the frame blank or black?"`

## Summary

- **Exported clips inspected**: 9 of 12 (`clip-01` through `clip-09`, 18 first/last frames).
- **Blank or black frames**: 0 of 18 inspected frames.
- **Unexported clips (disclosed gaps)**:
  - `clip-10`: `scripts.clip_10_concurrency` passed live (`run_2e18e2fad7fb440f`, exit 0, 11.82s), but writes a harness RunRecord without a TakeTurn RunPackage in `.taketurn/runs/`; `raw --clip 10` exited 2 (`REASON=run_not_found`). See `findings-F-P7-01.md` (F-P7-01).
  - `clip-11`: Not run per ADR-703 / task instructions; no retained Phase 6 RunPackage exists in `.taketurn/runs/` (Phase 6 Sprint 3 timed out at 600s under F-P6-02 with `run_ids: []`). `raw --clip 11` exited 2 (`REASON=run_not_found`). See `findings-F-P7-01.md` (F-P7-02).
  - `clip-12`: Not run per ADR-703 / task instructions; no retained Phase 6 RunPackage exists in `.taketurn/runs/` (Phase 6 Sprint 3 timed out at 600s under F-P6-02 with `run_ids: []`). `raw --clip 12` exited 2 (`REASON=run_not_found`). See `findings-F-P7-01.md` (F-P7-02).

## Frame-by-Frame Observations

| Clip | Position | Frame Path | 4x4 Board Visible | Blank/Black | Observed Content |
|---|---|---|---|---|---|
| 01 | First | `clips/raw/clip-01/frames/0000-start.png` | Yes | No | 4x4 board with `2` and `4` tiles in row 2; SCORE, BEST, NEXT, Undo/Restart/Exit visible on light-beige UI. |
| 01 | Last | `clips/raw/clip-01/frames/0001-final.png` | Yes | No | 4x4 board with three `4` tiles in row 1 and one `2` tile in bottom-left; SCORE 8, BEST 192, Favur 2048 title bar. |
| 02 | First | `clips/raw/clip-02/frames/0000-start.png` | Yes | No | 4x4 board with two `2` tiles in row 1 and one `4` tile in row 2 col 2; SCORE 0, BEST 192. |
| 02 | Last | `clips/raw/clip-02/frames/0002-final.png` | Yes | No | 4x4 board with `2`, `8`, `4` along row 1 and `2` in row 3; SCORE 16, BEST 192. |
| 03 | First | `clips/raw/clip-03/frames/0000-start.png` | Yes | No | 4x4 board with two `2` tiles in row 1 (cols 1-2) and one `4` tile in row 2 col 2; SCORE 0, BEST 192. |
| 03 | Last | `clips/raw/clip-03/frames/0002-final.png` | Yes | No | 4x4 board with `2`, `8`, `4` on row 1 and `2` on row 3; SCORE 16, BEST 192. |
| 04 | First | `clips/raw/clip-04/frames/0000-start.png` | Yes | No | 4x4 board with two `64` tiles in row 1 (cols 1-2); SCORE 0, BEST 192. |
| 04 | Last | `clips/raw/clip-04/frames/0003-final.png` | Yes | No | 4x4 board with yellow `128` tile in top-left and `2` tile in bottom-left; SCORE 128, BEST 192. |
| 05 | First | `clips/raw/clip-05/frames/0000-start.png` | Yes | No | 4x4 board with `2` in row 1 col 4 and `2` in row 2 col 2; SCORE 0, BEST 192, Favur 2048 title bar. |
| 05 | Last | `clips/raw/clip-05/frames/0002-final.png` | Yes | No | 4x4 board with three `2` tiles in column 1 (rows 1, 2, 4); SCORE 0, BEST 192. |
| 06 | First | `clips/raw/clip-06/frames/0000-setup.png` | Yes | No | 4x4 board with 15 tiles (`8` and `16`) and 1 empty slot in bottom-left; SCORE 0, BEST 192. |
| 06 | Last | `clips/raw/clip-06/frames/0001-game-over.png` | Yes | No | Full 4x4 board filled with `2`, `8`, and `16` tiles; SCORE 0, BEST 192, Favur 2048 title bar. |
| 07 | First | `clips/raw/clip-07/frames/0000-start.png` | Yes | No | Package-tour clip: 4x4 board with two `2` tiles on the right side; full UI rendered. |
| 07 | Last | `clips/raw/clip-07/frames/0001-final.png` | Yes | No | Package-tour clip: 4x4 board with `4`, `2`, `2` in bottom row; SCORE 4, BEST 192. |
| 08 | First | `clips/raw/clip-08/frames/0000-final.png` | Yes | No | Shipped stage: 4x4 board with two `4` tiles in top row and `2` in bottom row; SCORE 4, BEST 192. |
| 08 | Last | `clips/raw/clip-08/frames/0001-final.png` | Yes | No | Patch-1 stage: 4x4 board with `8` in top-left and `2` in bottom-left; full UI rendered. |
| 09 | First | `clips/raw/clip-09/frames/0000-final.png` | Yes | No | Shipped stage: 4x4 board with two `4` tiles in top row and `2` in bottom row; full UI rendered. |
| 09 | Last | `clips/raw/clip-09/frames/0001-final.png` | Yes | No | Patch-1 stage: 4x4 board with `8` in top-left and `2` in bottom-left; SCORE 12, BEST 192. |
| 10 | First/Last | *(not exported)* | N/A | N/A | `raw --clip 10` exited 2 (`REASON=run_not_found`); see F-P7-01. |
| 11 | First/Last | *(not exported)* | N/A | N/A | No retained Phase 6 RunPackage; `raw --clip 11` exited 2 (`REASON=run_not_found`); see F-P7-02. |
| 12 | First/Last | *(not exported)* | N/A | N/A | No retained Phase 6 RunPackage; `raw --clip 12` exited 2 (`REASON=run_not_found`); see F-P7-02. |
