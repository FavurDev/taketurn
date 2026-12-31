#!/bin/sh
# What TakeTurn's own window needs on Ubuntu 24.04 and later, for a runner: needs_linux.sh [build]
# The same list is in native/README.md. A PC with Chrome has all but the first two, which are a screen for a computer without one.
set -e
again="python3 $(dirname "$0")/../../../tools/again.py"  # a download that stands still gets a second try
$again 120 sudo apt-get update -q
$again 240 sudo apt-get install -yq --no-install-recommends xvfb xauth \
  libnss3 libnspr4 libatk1.0-0t64 libatk-bridge2.0-0t64 libcups2t64 libdrm2 libgbm1 libasound2t64 libxkbcommon0 \
  libxcomposite1 libxdamage1 libxrandr2 libxfixes3 libpango-1.0-0 libcairo2
if [ "$1" = build ]; then $again 240 sudo apt-get install -yq --no-install-recommends g++ make cmake libx11-dev; fi
