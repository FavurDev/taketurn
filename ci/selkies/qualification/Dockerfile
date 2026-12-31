# The desktop that the live tests run on: the pinned base, the overlay for the desktop's own Python,
# and beside them CPython 3.13 with the wheel under test. qualify.py puts the files together.
ARG BASE
FROM ${BASE}
COPY selkies-security.txt requirements.txt wheel.txt /opt/qualify/
COPY wheel/ /opt/qualify/wheel/
COPY python/ /opt/qualify/python/
# Since Selkies 2.3 the desktop uses no Python, and its image has none of the packages in the overlay. The
# overlay stays because the record names it by its checksum, and Favur expects that.
RUN /lsiopy/bin/python3 -I -m pip install --no-cache-dir --no-compile --require-hashes --no-deps \
      --only-binary=:all: -r /opt/qualify/selkies-security.txt \
    && /lsiopy/bin/python3 -I -m pip check
RUN cd /opt/qualify \
    && chmod +x python/bin/python3.13 \
    && python/bin/python3.13 -m venv /opt/qualify/venv \
    && venv/bin/python -I -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.txt \
    && venv/bin/python -I -m pip install --no-cache-dir --require-hashes --no-deps --no-index -r wheel.txt \
    && venv/bin/python -I -m pip check
