FROM ghcr.io/linuxserver/baseimage-selkies:ubunturesolute@sha256:e73f4ce644db0e9ba8deb33f03b559c880e3e3eec78046252a178c2ee3c2b6f6
RUN apt-get update && apt-get install -y --no-install-recommends \
      xterm git curl ca-certificates iproute2 x11-utils \
      python3-gi gir1.2-atspi-2.0 gir1.2-gtk-3.0 at-spi2-core \
      pulseaudio-utils ffmpeg socat \
    && rm -rf /var/lib/apt/lists/*
COPY root/ /