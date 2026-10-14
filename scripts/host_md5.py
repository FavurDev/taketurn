import hashlib

paths = [
    "src/taketurn/window/adapters/linux_x11.py",
    "demos/2048game/taketurn-demo/spikes/s2_blackbox_attach.py",
    "demos/2048game/taketurn-demo/spikes/_common.py",
]
for p in paths:
    with open(p, "rb") as f:
        print(hashlib.md5(f.read()).hexdigest(), p)
