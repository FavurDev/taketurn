# Throwaway MAC-1 verification helper (not a product utility).
# Extracts all frames from the s6 WebP, checks pairwise distinctness,
# and writes a side-by-side composite PNG for visual inspection.
import sys
from pathlib import Path

from PIL import Image

here = Path(__file__).resolve().parent
webp = here / "spikes" / "out" / "s6-windows.webp"
out = here / "tmp"
out.mkdir(exist_ok=True)

img = Image.open(webp)
n = int(getattr(img, "n_frames", 1))
frames = []
for i in range(n):
    img.seek(i)
    frames.append(img.convert("RGB").copy())
img.close()

distinct = len({f.tobytes() for f in frames}) == n
w, h = frames[0].size
comp = Image.new("RGB", (w * n, h), "white")
for i, f in enumerate(frames):
    comp.paste(f, (i * w, 0))
comp.save(out / "s6_frames_composite.png")

print(f"n_frames={n} pairwise_distinct={distinct} size={frames[0].size}")
sys.exit(0 if n > 1 and distinct else 1)
