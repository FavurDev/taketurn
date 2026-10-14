# Throwaway R1 sync image (not a product artifact; deleted after the run).
FROM ghcr.io/linuxserver/baseimage-selkies:ubunturesolute@sha256:e73f4ce644db0e9ba8deb33f03b559c880e3e3eec78046252a178c2ee3c2b6f6
ENV PIXELFLUX_WAYLAND=false
COPY src /workspace/src
COPY demos /workspace/demos
COPY pyproject.toml poetry.lock README.md LICENSE /workspace/
WORKDIR /workspace/demos/2048game/taketurn-demo
