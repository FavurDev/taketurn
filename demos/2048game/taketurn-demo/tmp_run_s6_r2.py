# Throwaway Task 6 round-2 live-run helper (not a product utility).
# Runs the Spike 6 per-move capture live, passing the real window_observe
# observation id (captured by the parent agent) via the S6_OBS_ID env var.
import os
import sys

from spikes.s6_per_move_capture import main

if __name__ == "__main__":
    obs_id = os.environ.get("S6_OBS_ID", "")
    argv = ["--moves", "1000", "--webp", "--assert"]
    if obs_id:
        argv += ["--window-observe-observation-id", obs_id]
    sys.exit(main(argv))
