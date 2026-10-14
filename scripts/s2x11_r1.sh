#!/bin/sh
# R1 single scripted X11 run (host-executed). Container tt-x11, DISPLAY=:1.
set -eu
C=tt-x11
docker inspect --format '{{.Image}}' "$C"
docker ps --filter "name=$C" --format '{{.Names}} {{.Status}}'
rm -rf /tmp/s2x11_seed
mkdir -p /tmp/s2x11_seed
cp -r demos/2048game/taketurn-demo/spikes demos/2048game/taketurn-demo/pyproject.toml demos/2048game/taketurn-demo/poetry.lock /tmp/s2x11_seed/
cp -r demos/2048game/src /tmp/s2x11_seed/game_src
cp -r src /tmp/s2x11_seed/taketurn_src
docker cp /tmp/s2x11_seed "$C:/tmp/seed"
docker exec "$C" sh -c 'set -eu; export DISPLAY=:1; export SDL_VIDEODRIVER=x11; export SDL_AUDIODRIVER=dummy; export HOME=/root; cd /workspace/demos/2048game/taketurn-demo; ls /tmp/seed; export PATH="$HOME/.local/bin:$PATH"; poetry --version; poetry install --no-interaction; poetry run python spikes/s2_blackbox_attach.py --platform x11 --assert || poetry run python spikes/s2_blackbox_attach.py --platform linux --assert; echo EXIT=$?; cat spikes/out/s2_x11.json 2>/dev/null || cat spikes/out/s2_linux.json 2>/dev/null || true; ls -R .taketurn/runs 2>/dev/null | head -50 || true'
mkdir -p /tmp/s2x11_out
docker cp "$C:/workspace/demos/2048game/taketurn-demo/spikes/out/." /tmp/s2x11_out/ || true
docker cp "$C:/workspace/demos/2048game/taketurn-demo/docs/img/." /tmp/s2x11_out/ || true
ls -la /tmp/s2x11_out/
