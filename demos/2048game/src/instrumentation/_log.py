"""Game-side diagnostics seam (Phase 2 Sprint 2 Task 8). Stdlib only, no imports."""

PREFIX = "favur2048: instrumentation"


def emit_line(stream, message):
    """Write exactly one sanitised prefixed line; swallow OSError and closed-stream ValueError.

    Args:
        stream: Writable text stream receiving the line; flushed when it
            exposes a callable flush attribute.
        message: Payload coerced with str(); carriage returns and newlines
            are collapsed to single spaces.

    Returns:
        None. OSError and ValueError from a broken or closed stream are
        swallowed so diagnostics can never raise.
    """
    body = str(message).replace("\r", " ").replace("\n", " ")
    while "  " in body:
        body = body.replace("  ", " ")
    body = body.strip()
    line = PREFIX + " " + body + "\n"
    try:
        stream.write(line)
        flush = getattr(stream, "flush", None)
        if callable(flush):
            flush()
    except OSError:
        return
    except ValueError:
        return
    return
