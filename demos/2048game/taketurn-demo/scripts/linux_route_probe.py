"""Ordered Linux X11 route probe (Phase 5 Sprint 1 Task 6, ADR-510, OQ-P5-01).

Probes the Docker ``tt-x11`` route (D1..D4) and the WSL2 Ubuntu + Xvfb + openbox
route (W1..W8) in OQ-P5-01 order, stopping each route at its first failing step
and stopping the probe at the first open route. Persists the resulting
``LinuxRouteRecord`` atomically as JSON and Markdown with redacted 20-line
per-stream excerpts. Stdlib plus ``harness.secret_scan`` only.
"""

from __future__ import annotations

import argparse
import errno
import itertools
import json
import os
import platform
import shlex
import subprocess
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from harness.secret_scan import DEFAULT_KNOWN_SECRET_ENV, detect_line, mask_value

SCHEMA: str = "taketurn-demo/linux-route-record/1"
ROUTE_ORDER: tuple[str, ...] = ("docker", "wsl2")
DOCKER_IMAGE: str = (
    "ghcr.io/linuxserver/baseimage-selkies:ubunturesolute"
    "@sha256:65efeffcbee232868721de574ae0ef1bb1350b166f15301743f38250ebe4a814"
)
DOCKER_CONTAINER: str = "tt-x11"
STEP_TIMEOUT_S: float = 120.0
LONG_TIMEOUT_S: float = 900.0
EXCERPT_MAX_LINES: int = 20
EXIT_TIMEOUT: int = -1
EXIT_POLICY_REJECTED: int = -2
DISTRO_PLACEHOLDER: str = "<distro>"
SMOKE_MODULE: str = "scripts.clip_01_blackbox"
WSL2_DEVIATION: str = "wsl2-ubuntu-xvfb: not the pinned tt-x11 image (OQ-P5-01)"
RECORD_DIR_RELATIVE: str = "docs/evidence/phase-5-linux"
RECORD_JSON_NAME: str = "linux-route-record.json"
RECORD_MD_NAME: str = "linux-route-record.md"
REQUIRED_RUN_SCRIPTS: tuple[str, ...] = (
    "clip_01_blackbox",
    "clip_02_ttic_setup",
    "clip_03_mcp_setup",
    "clip_04_achievement",
    "clip_05_twist",
    "clip_06_undo_gameover",
    "clip_07_package_tour",
    "clip_08_regression",
    "clip_09_replay_drift",
    "clip_10_concurrency",
    "subsuite6",
)
DEMO_ROOT: Path = Path(__file__).resolve().parents[1]
REPO_ROOT_DEFAULT: Path = Path(__file__).resolve().parents[4]

_VALID_STEP_IDS: frozenset[str] = frozenset(
    ("D1", "D2", "D3", "D4", "W1", "W2", "W3", "W4", "W5", "W6", "W7", "W8")
)
_TMP_COUNTER = itertools.count(1)


@dataclass(frozen=True)
class RouteStep:
    """Single command invocation within a probe step."""

    id: str
    argv: tuple[str, ...]
    timeout_s: float


@dataclass(frozen=True)
class StepPlan:
    """Ordered command plan and aggregation mode for one probe step."""

    id: str
    commands: tuple[RouteStep, ...]
    mode: str


@dataclass(frozen=True)
class StepOutcome:
    """Raw outcome returned by a step runner for one command."""

    exit_code: int
    stdout: str
    stderr: str
    elapsed_s: float


@dataclass(frozen=True)
class StepRecord:
    """Persisted, redacted record for one attempted probe step."""

    id: str
    command: str
    exit_code: int
    stdout_excerpt: str
    stderr_excerpt: str
    started_utc: str
    elapsed_s: float
    ok: bool


@dataclass(frozen=True)
class RouteRecord:
    """Persisted outcome for one Linux route (docker or wsl2)."""

    route: str
    verdict: str
    steps: tuple[StepRecord, ...] = ()
    closed_at_step: str | None = None
    deviation: str | None = None


@dataclass(frozen=True)
class RouteRun:
    """Persisted Linux clip or sub-suite run entry."""

    script: str
    command: str
    platform: str = "linux-x11"
    environment: str = ""
    exit_code: int | None = None
    run_id: str | None = None
    run_status: str | None = None
    package_listing: tuple[str, ...] = ()


@dataclass(frozen=True)
class LinuxRouteRecord:
    """Top-level ``taketurn-demo/linux-route-record/1`` record."""

    schema: str
    host: dict[str, str]
    order: tuple[str, ...]
    routes: tuple[RouteRecord, ...]
    runs: tuple[RouteRun, ...]
    ac7_verdict: str


@dataclass
class ProbeState:
    """Local mutable state carried across steps within a single probe run."""

    distro: str | None = None



def docker_step_plans(repo_root: Path) -> tuple[StepPlan, ...]:
    """Build the ordered D1..D4 step plans for the Docker ``tt-x11`` route.

    Args:
        repo_root: Repository root bind-mounted into ``/workspace`` at D3.

    Returns:
        Tuple of ``StepPlan`` entries in D1..D4 order.
    """
    smoke_payload = (
        "cd /workspace/demos/2048game/taketurn-demo && "
        "DISPLAY=:1 SDL_VIDEODRIVER=x11 SDL_AUDIODRIVER=dummy "
        "PYTHONPATH=/workspace/src:/workspace/demos/2048game/taketurn-demo "
        f"poetry run python -m {SMOKE_MODULE} --platform linux"
    )
    return (
        StepPlan(
            "D1",
            (RouteStep("D1", ("docker", "version", "--format", "{{.Server.Version}}"), STEP_TIMEOUT_S),),
            "all",
        ),
        StepPlan(
            "D2",
            (
                RouteStep("D2", ("docker", "image", "inspect", DOCKER_IMAGE), STEP_TIMEOUT_S),
                RouteStep("D2", ("docker", "pull", DOCKER_IMAGE), LONG_TIMEOUT_S),
            ),
            "any",
        ),
        StepPlan(
            "D3",
            (
                RouteStep(
                    "D3",
                    (
                        "docker",
                        "run",
                        "-d",
                        "--name",
                        DOCKER_CONTAINER,
                        "-e",
                        "PIXELFLUX_WAYLAND=false",
                        "-e",
                        "DISPLAY=:1",
                        "-p",
                        "3000:3000",
                        "-v",
                        f"{repo_root}:/workspace",
                        DOCKER_IMAGE,
                    ),
                    STEP_TIMEOUT_S,
                ),
            ),
            "all",
        ),
        StepPlan(
            "D4",
            (
                RouteStep(
                    "D4",
                    (
                        "docker",
                        "exec",
                        "-w",
                        "/workspace/demos/2048game/taketurn-demo",
                        DOCKER_CONTAINER,
                        "sh",
                        "-c",
                        smoke_payload,
                    ),
                    STEP_TIMEOUT_S,
                ),
            ),
            "all",
        ),
    )


def wsl2_step_plans() -> tuple[StepPlan, ...]:
    """Build the ordered W1..W8 step plans for the WSL2 Ubuntu + Xvfb route.

    Returns:
        Tuple of ``StepPlan`` entries in W1..W8 order with ``<distro>``
        placeholders in W3..W8.
    """
    wsl = ("wsl.exe", "-d", DISTRO_PLACEHOLDER, "--")
    xvfb_payload = (
        "(pgrep -x Xvfb >/dev/null || (Xvfb :1 -screen 0 1280x1024x24 >/tmp/xvfb.log 2>&1 &)); "
        "sleep 2; "
        "(DISPLAY=:1 pgrep -x openbox >/dev/null || (DISPLAY=:1 openbox >/tmp/openbox.log 2>&1 &)); "
        "sleep 1; "
        "(xdpyinfo -display :1 >/dev/null 2>&1 || pgrep -x Xvfb >/dev/null)"
    )
    smoke_payload = (
        "cd $HOME/taketurn/demos/2048game/taketurn-demo && "
        "DISPLAY=:1 WAYLAND_DISPLAY= SDL_VIDEODRIVER=x11 SDL_AUDIODRIVER=dummy "
        "PYTHONPATH=$HOME/taketurn/src:$HOME/taketurn/demos/2048game/taketurn-demo "
        f"poetry run python -m {SMOKE_MODULE} --platform linux"
    )
    return (
        StepPlan("W1", (RouteStep("W1", ("wsl.exe", "--status"), STEP_TIMEOUT_S),), "all"),
        StepPlan("W2", (RouteStep("W2", ("wsl.exe", "--list", "--verbose"), STEP_TIMEOUT_S),), "all"),
        StepPlan("W3", (RouteStep("W3", (*wsl, "uname", "-a"), STEP_TIMEOUT_S),), "all"),
        StepPlan(
            "W4",
            (
                RouteStep("W4", (*wsl, "sh", "-c", "command -v Xvfb && command -v openbox"), STEP_TIMEOUT_S),
                RouteStep(
                    "W4",
                    (*wsl, "sudo", "-n", "apt-get", "install", "-y", "xvfb", "openbox"),
                    LONG_TIMEOUT_S,
                ),
            ),
            "any",
        ),
        StepPlan(
            "W5",
            (
                RouteStep(
                    "W5",
                    (*wsl, "sh", "-c", "command -v uv || curl -LsSf https://astral.sh/uv/install.sh | sh"),
                    STEP_TIMEOUT_S,
                ),
                RouteStep(
                    "W5",
                    (*wsl, "sh", "-c", "export PATH=$HOME/.local/bin:$PATH; uv python install 3.13"),
                    LONG_TIMEOUT_S,
                ),
            ),
            "all",
        ),
        StepPlan(
            "W6",
            (
                RouteStep(
                    "W6",
                    (
                        *wsl,
                        "sh",
                        "-c",
                        (
                            "git -C $HOME/taketurn rev-parse --git-dir >/dev/null 2>&1 || "
                            "git -c core.autocrlf=false clone https://github.com/FavurDev/taketurn.git $HOME/taketurn"
                        ),
                    ),
                    LONG_TIMEOUT_S,
                ),
                RouteStep(
                    "W6",
                    (*wsl, "sh", "-c", "cd $HOME/taketurn/demos/2048game/taketurn-demo && poetry install"),
                    LONG_TIMEOUT_S,
                ),
                RouteStep(
                    "W6",
                    (
                        *wsl,
                        "sh",
                        "-c",
                        (
                            "cd $HOME/taketurn/demos/2048game && python3 -m venv .venv && "
                            ".venv/bin/pip install -r requirements-instrumentation.txt"
                        ),
                    ),
                    LONG_TIMEOUT_S,
                ),
            ),
            "all",
        ),
        StepPlan("W7", (RouteStep("W7", (*wsl, "sh", "-c", xvfb_payload), STEP_TIMEOUT_S),), "all"),
        StepPlan("W8", (RouteStep("W8", (*wsl, "sh", "-c", smoke_payload), STEP_TIMEOUT_S),), "all"),
    )


def route_plans(route: str, repo_root: Path) -> tuple[StepPlan, ...]:
    """Return the step plans for a named Linux route.

    Args:
        route: Route name (``"docker"`` or ``"wsl2"``).
        repo_root: Repository root path for Docker bind mounts.

    Returns:
        Ordered tuple of ``StepPlan`` entries.

    Raises:
        ValueError: If ``route`` is not in ``ROUTE_ORDER``.
    """
    if route == "docker":
        return docker_step_plans(repo_root)
    if route == "wsl2":
        return wsl2_step_plans()
    raise ValueError(f"unknown route: {route}")


def parse_ubuntu_distro(stdout: str) -> str | None:
    """Extract the first Ubuntu WSL2 distribution name from ``wsl --list --verbose``.

    Args:
        stdout: Decoded stdout from ``wsl.exe --list --verbose``.

    Returns:
        The Ubuntu distribution name if a version-2 Ubuntu row is present,
        otherwise ``None``.
    """
    for raw_line in stdout.splitlines():
        line = raw_line.replace("\x00", "").strip()
        if not line:
            continue
        if line.startswith("*"):
            line = line[1:].strip()
        tokens = line.split()
        if len(tokens) < 3:
            continue
        if tokens[0].upper() == "NAME" and tokens[-1].upper() == "VERSION":
            continue
        name = tokens[0]
        version = tokens[-1]
        if version == "2" and "ubuntu" in name.lower():
            return name
    return None


def evaluate_step(
    step_id: str,
    outcome: StepOutcome,
    state: ProbeState | None = None,
) -> bool:
    """Evaluate whether a step command outcome satisfies its step criteria.

    Args:
        step_id: Step identifier (``D1``..``D4`` or ``W1``..``W8``).
        outcome: Raw ``StepOutcome`` from the runner.
        state: Optional per-probe mutable state updated with the discovered
            distro at W2.

    Returns:
        ``True`` if the step succeeded, ``False`` otherwise.
    """
    if step_id not in _VALID_STEP_IDS:
        raise ValueError(f"unknown step id: {step_id}")
    if outcome.exit_code != 0:
        return False
    if step_id == "D1":
        return bool(outcome.stdout.strip())
    if step_id == "W2":
        distro = parse_ubuntu_distro(outcome.stdout)
        if distro is None:
            return False
        if state is not None:
            state.distro = distro
        return True
    if step_id in ("D4", "W8"):
        return "RUN_STATUS=passed" in outcome.stdout
    return True


def decode_output(raw: bytes | str | None) -> str:
    """Decode subprocess stdout/stderr, handling WSL2 UTF-16LE output.

    Args:
        raw: Raw ``bytes``, ``str``, or ``None`` from ``subprocess.run``.

    Returns:
        Decoded text with embedded NUL characters stripped.
    """
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw.replace("\x00", "")
    if not raw:
        return ""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace").replace("\x00", "")
    if b"\x00" in raw:
        return raw.decode("utf-16-le", errors="replace").replace("\x00", "")
    return raw.decode("utf-8", errors="replace")


def load_known_secrets(env: Mapping[str, str] | None = None) -> tuple[str, ...]:
    """Collect non-empty known secret values from configured environment keys.

    Args:
        env: Optional environment mapping; defaults to ``os.environ``.

    Returns:
        Tuple of secret values to mask in excerpts.
    """
    source = os.environ if env is None else env
    keys: Sequence[str] = (
        (DEFAULT_KNOWN_SECRET_ENV,)
        if isinstance(DEFAULT_KNOWN_SECRET_ENV, str)
        else DEFAULT_KNOWN_SECRET_ENV
    )
    values: list[str] = []
    for key in keys:
        val = source.get(key, "").strip()
        if val:
            values.append(val)
    return tuple(values)


def redact_excerpt(
    text: str,
    known_secrets: Sequence[str] = (),
    *,
    max_lines: int = EXCERPT_MAX_LINES,
) -> str:
    """Redact secrets and bound a stream excerpt to ``max_lines`` lines.

    Args:
        text: Raw stdout or stderr text.
        known_secrets: Literal secret values to mask in addition to pattern matches.
        max_lines: Maximum number of lines to keep per stream.

    Returns:
        Redacted excerpt bounded to at most ``max_lines`` lines.
    """
    if not text:
        return ""
    raw_lines = text.splitlines()
    bounded = raw_lines[:max_lines]
    redacted_lines: list[str] = []
    for line in bounded:
        cleaned = line
        for secret in known_secrets:
            if secret and secret in cleaned:
                cleaned = cleaned.replace(secret, mask_value(secret))
        for _kind, matched in detect_line(cleaned, known_secrets=known_secrets):
            if matched and matched in cleaned:
                cleaned = cleaned.replace(matched, mask_value(matched))
        redacted_lines.append(cleaned)
    return "\n".join(redacted_lines)


def resolve_step(step: RouteStep, distro: str | None) -> RouteStep:
    """Substitute the discovered WSL2 distro into ``<distro>`` argv placeholders.

    Args:
        step: Planned ``RouteStep``.
        distro: Discovered WSL2 distribution name, or ``None``.

    Returns:
        ``RouteStep`` with ``<distro>`` replaced when ``distro`` is set.
    """
    if DISTRO_PLACEHOLDER not in step.argv:
        return step
    if distro is None:
        raise ValueError(f"distro must be discovered before resolving step {step.id}")
    resolved_argv = tuple(distro if arg == DISTRO_PLACEHOLDER else arg for arg in step.argv)
    return RouteStep(id=step.id, argv=resolved_argv, timeout_s=step.timeout_s)


def subprocess_run_step(step: RouteStep) -> StepOutcome:
    """Execute one ``RouteStep`` via ``subprocess.run`` without a shell.

    Maps timeouts to ``EXIT_TIMEOUT`` (-1) and missing/permission-denied
    executables to ``EXIT_POLICY_REJECTED`` (-2).

    Args:
        step: ``RouteStep`` specifying argv and timeout.

    Returns:
        ``StepOutcome`` with exit code, decoded stdout/stderr, and elapsed time.
    """
    t0 = time.monotonic()
    try:
        completed = subprocess.run(
            list(step.argv),
            capture_output=True,
            timeout=step.timeout_s,
            check=False,
        )
        elapsed = time.monotonic() - t0
        return StepOutcome(
            exit_code=completed.returncode,
            stdout=decode_output(completed.stdout),
            stderr=decode_output(completed.stderr),
            elapsed_s=elapsed,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed = time.monotonic() - t0
        stderr_body = decode_output(exc.stderr)
        timeout_note = f"timeout after {int(step.timeout_s)}s"
        stderr_text = f"{stderr_body}\n{timeout_note}".strip() if stderr_body else timeout_note
        return StepOutcome(
            exit_code=EXIT_TIMEOUT,
            stdout=decode_output(exc.stdout),
            stderr=stderr_text,
            elapsed_s=elapsed,
        )
    except PermissionError as exc:
        elapsed = time.monotonic() - t0
        return StepOutcome(
            exit_code=EXIT_POLICY_REJECTED,
            stdout="",
            stderr=f"policy rejected: {exc}",
            elapsed_s=elapsed,
        )
    except FileNotFoundError as exc:
        elapsed = time.monotonic() - t0
        return StepOutcome(
            exit_code=127,
            stdout="",
            stderr=str(exc),
            elapsed_s=elapsed,
        )
    except OSError as exc:
        elapsed = time.monotonic() - t0
        if exc.errno in (errno.EACCES, errno.EPERM):
            return StepOutcome(
                exit_code=EXIT_POLICY_REJECTED,
                stdout="",
                stderr=f"policy rejected: {exc}",
                elapsed_s=elapsed,
            )
        return StepOutcome(
            exit_code=1,
            stdout="",
            stderr=str(exc),
            elapsed_s=elapsed,
        )



def compute_ac7_verdict(
    routes: Sequence[RouteRecord],
    runs: Sequence[RouteRun],
) -> str:
    """Compute the AC-7 verdict (``"a"``, ``"b"``, or ``"pending"``).

    Args:
        routes: Probed route records.
        runs: Recorded Linux clip/suite runs.

    Returns:
        ``"b"`` when no route is ``"open"``; ``"a"`` when an open route exists
        and every script in ``REQUIRED_RUN_SCRIPTS`` has a passing ``linux-x11``
        run; otherwise ``"pending"``.
    """
    has_open = any(route.verdict == "open" for route in routes)
    if not has_open:
        return "b"
    passed_scripts = {
        run.script
        for run in runs
        if (
            run.platform == "linux-x11"
            and run.exit_code == 0
            and run.run_status == "passed"
            and bool(run.run_id)
            and bool(run.package_listing)
        )
    }
    if all(script in passed_scripts for script in REQUIRED_RUN_SCRIPTS):
        return "a"
    return "pending"


def _default_host_info() -> dict[str, str]:
    """Build host metadata for the top-level ``LinuxRouteRecord``."""
    return {
        "os": f"{platform.system()} {platform.release()}".strip(),
        "machine": platform.machine(),
        "python": platform.python_version(),
        "hostname": platform.node(),
    }


def _default_clock() -> datetime:
    """Return the current UTC ``datetime``."""
    return datetime.now(UTC)


def _format_utc(value: datetime | str) -> str:
    """Format a ``datetime`` or ISO string as an ISO-8601 UTC ``Z`` string."""
    if isinstance(value, str):
        return value
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


class LinuxRouteProbe:
    """Ordered OQ-P5-01 Linux X11 route probe with injectable runner seam."""

    def __init__(
        self,
        *,
        run_step: Callable[[RouteStep], StepOutcome] | None = None,
        repo_root: Path | None = None,
        known_secrets: Sequence[str] | None = None,
        now: Callable[[], str] | None = None,
        emit: Callable[[str], object] | None = None,
        host_info: dict[str, str] | None = None,
        stdout: TextIO | None = None,
    ) -> None:
        """Initialize the probe with optional injected dependencies.

        Args:
            run_step: Callable executing one ``RouteStep``; defaults to
                ``subprocess_run_step``.
            repo_root: Repository root for Docker bind mounts; defaults to
                ``REPO_ROOT_DEFAULT``.
            known_secrets: Secret strings to redact; defaults to
                ``load_known_secrets()``.
            now: Callable returning an ISO-8601 UTC timestamp string.
            emit: Optional callback receiving each emitted status line.
            host_info: Optional host metadata dictionary.
            stdout: Optional text stream for ``ROUTE=...`` progress lines.
        """
        self._run_step = subprocess_run_step if run_step is None else run_step
        self._repo_root = REPO_ROOT_DEFAULT if repo_root is None else Path(repo_root)
        self._known_secrets = load_known_secrets() if known_secrets is None else tuple(known_secrets)
        self._clock = _default_clock if now is None else now
        self._emit_cb = emit
        self._host_info = _default_host_info() if host_info is None else dict(host_info)
        self._stdout = stdout

    def _emit(self, line: str) -> None:
        """Emit one status line to the configured callback or stdout stream."""
        if self._emit_cb is not None:
            self._emit_cb(line)
        elif self._stdout is not None:
            self._stdout.write(f"{line}\n")

    def _run_route(self, route: str) -> RouteRecord:
        """Execute all steps for one route, stopping at the first failing step."""
        plans = route_plans(route, self._repo_root)
        state = ProbeState()
        records: list[StepRecord] = []

        for plan in plans:
            step_ok = False
            last_rec: StepRecord | None = None
            for planned_cmd in plan.commands:
                resolved = resolve_step(planned_cmd, state.distro)
                started_utc = _format_utc(self._clock())
                outcome = self._run_step(resolved)
                cmd_ok = evaluate_step(plan.id, outcome, state)
                last_rec = StepRecord(
                    id=plan.id,
                    command=shlex.join(resolved.argv),
                    exit_code=outcome.exit_code,
                    stdout_excerpt=redact_excerpt(outcome.stdout, known_secrets=self._known_secrets),
                    stderr_excerpt=redact_excerpt(outcome.stderr, known_secrets=self._known_secrets),
                    started_utc=started_utc,
                    elapsed_s=round(outcome.elapsed_s, 3),
                    ok=cmd_ok,
                )
                if plan.mode == "any":
                    if cmd_ok:
                        step_ok = True
                        break
                    if outcome.exit_code in (EXIT_TIMEOUT, EXIT_POLICY_REJECTED):
                        break
                else:
                    if not cmd_ok:
                        step_ok = False
                        break
                    step_ok = True

            if last_rec is not None:
                records.append(last_rec)
                self._emit(
                    f"ROUTE={route} STEP={plan.id} EXIT={last_rec.exit_code} OK={str(last_rec.ok).lower()}"
                )

            if not step_ok:
                return RouteRecord(
                    route=route,
                    verdict="closed",
                    steps=tuple(records),
                    closed_at_step=plan.id,
                    deviation=None,
                )

        deviation = WSL2_DEVIATION if route == "wsl2" else None
        return RouteRecord(
            route=route,
            verdict="open",
            steps=tuple(records),
            closed_at_step=None,
            deviation=deviation,
        )

    def probe(self, *, routes: Sequence[str] = ROUTE_ORDER) -> LinuxRouteRecord:
        """Probe the selected route(s) in OQ-P5-01 order.

        Args:
            routes: Ordered sequence of route names from ``ROUTE_ORDER``.

        Returns:
            Completed ``LinuxRouteRecord`` with computed ``ac7_verdict``.

        Raises:
            ValueError: If any route name is not in ``ROUTE_ORDER``.
        """
        selected = tuple(routes)
        for route_name in selected:
            if route_name not in ROUTE_ORDER:
                raise ValueError(f"unknown route selection: {route_name}")

        selected_set = set(selected)
        route_records: list[RouteRecord] = []
        opened = False
        for route_name in ROUTE_ORDER:
            if opened or route_name not in selected_set:
                route_records.append(
                    RouteRecord(
                        route=route_name,
                        verdict="not_attempted",
                        steps=(),
                        closed_at_step=None,
                        deviation=WSL2_DEVIATION if route_name == "wsl2" else None,
                    )
                )
                continue
            rec = self._run_route(route_name)
            route_records.append(rec)
            if rec.verdict == "open":
                opened = True

        verdict = compute_ac7_verdict(route_records, ())
        return LinuxRouteRecord(
            schema=SCHEMA,
            host=dict(self._host_info),
            order=ROUTE_ORDER,
            routes=tuple(route_records),
            runs=(),
            ac7_verdict=verdict,
        )


def record_to_dict(record: LinuxRouteRecord) -> dict[str, object]:
    """Serialize a ``LinuxRouteRecord`` into a JSON-compatible dictionary.

    Args:
        record: The ``LinuxRouteRecord`` to serialize.

    Returns:
        Dictionary matching ``taketurn-demo/linux-route-record/1``.
    """
    return {
        "schema": record.schema,
        "host": dict(record.host),
        "order": list(record.order),
        "routes": [
            {
                "route": r.route,
                "verdict": r.verdict,
                "steps": [
                    {
                        "id": s.id,
                        "command": s.command,
                        "exit_code": s.exit_code,
                        "stdout_excerpt": s.stdout_excerpt,
                        "stderr_excerpt": s.stderr_excerpt,
                        "started_utc": s.started_utc,
                        "elapsed_s": s.elapsed_s,
                        "ok": s.ok,
                    }
                    for s in r.steps
                ],
                "closed_at_step": r.closed_at_step,
                "deviation": r.deviation,
            }
            for r in record.routes
        ],
        "runs": [
            {
                "script": run.script,
                "command": run.command,
                "platform": run.platform,
                "environment": run.environment,
                "exit_code": run.exit_code,
                "run_id": run.run_id,
                "run_status": run.run_status,
                "package_listing": list(run.package_listing),
            }
            for run in record.runs
        ],
        "ac7_verdict": record.ac7_verdict,
    }


def render_markdown(record: LinuxRouteRecord) -> str:
    """Render a ``LinuxRouteRecord`` as a human-readable Markdown report.

    Args:
        record: The ``LinuxRouteRecord`` to render.

    Returns:
        Markdown document string ending with a trailing newline.
    """
    host_summary = (
        f"- **Host**: `{record.host.get('os', '')}` / `{record.host.get('machine', '')}` / "
        f"Python `{record.host.get('python', '')}`"
    )
    lines: list[str] = [
        "# Linux X11 Route Probe Record",
        "",
        f"- **Schema**: `{record.schema}`",
        f"- ac7_verdict: {record.ac7_verdict}",
        f"- **Order**: `{', '.join(record.order)}`",
        host_summary,
        "",
    ]

    for route in record.routes:
        lines.append(f"## Route: {route.route}")
        lines.append("")
        lines.append(f"- **Verdict**: `{route.verdict}`")
        lines.append(f"- **Closed at step**: `{route.closed_at_step}`")
        if route.deviation is not None:
            lines.append(f"- **Deviation**: {route.deviation}")
        lines.append("")

        if not route.steps:
            lines.append("_No steps attempted._")
            lines.append("")
            continue

        for step in route.steps:
            lines.append(f"### Step {step.id}")
            lines.append("")
            lines.append(f"- **Command**: `{step.command}`")
            lines.append(f"- **Exit code**: `{step.exit_code}`")
            lines.append(f"- **OK**: `{str(step.ok).lower()}`")
            lines.append(f"- **Started UTC**: `{step.started_utc}`")
            lines.append(f"- **Elapsed (s)**: `{step.elapsed_s}`")
            lines.append("")
            lines.append("```text")
            lines.append(step.stdout_excerpt if step.stdout_excerpt else "(empty stdout)")
            lines.append("```")
            lines.append("")
            lines.append("```text")
            lines.append(step.stderr_excerpt if step.stderr_excerpt else "(empty stderr)")
            lines.append("```")
            lines.append("")

    if record.runs:
        lines.append("## Runs")
        lines.append("")
        for run in record.runs:
            lines.append(
                f"- `{run.script}` (`{run.platform}`): exit=`{run.exit_code}` "
                f"status=`{run.run_status}` run_id=`{run.run_id}`"
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _atomic_write_text(
    target: Path,
    payload: str,
    replace: Callable[[Path, Path], object],
) -> None:
    """Write ``payload`` to ``target`` atomically via a sibling temp file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    seq = next(_TMP_COUNTER)
    tmp_path = target.parent / f".{target.name}.tmp-{os.getpid()}-{seq}"
    try:
        with tmp_path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        replace(tmp_path, target)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def write_linux_route_record(
    record: LinuxRouteRecord,
    output_dir: Path,
    *,
    replace: Callable[[Path, Path], object] = os.replace,
) -> tuple[Path, Path]:
    """Persist ``LinuxRouteRecord`` JSON and Markdown companions atomically.

    Args:
        record: The ``LinuxRouteRecord`` to persist.
        output_dir: Directory receiving ``linux-route-record.json`` and
            ``linux-route-record.md``.
        replace: Injectable atomic replace callable; defaults to ``os.replace``.

    Returns:
        Tuple of ``(json_path, md_path)``.
    """
    out = Path(output_dir)
    json_path = out / RECORD_JSON_NAME
    md_path = out / RECORD_MD_NAME
    json_payload = json.dumps(record_to_dict(record), indent=2, sort_keys=False, ensure_ascii=False) + "\n"
    md_payload = render_markdown(record)
    _atomic_write_text(json_path, json_payload, replace)
    _atomic_write_text(md_path, md_payload, replace)
    return json_path, md_path


def dry_run_lines(route: str, repo_root: Path) -> list[str]:
    """Return the ordered ``--dry-run`` plan lines without executing any command.

    Args:
        route: ``"all"``, ``"docker"``, or ``"wsl2"``.
        repo_root: Repository root for Docker bind mounts.

    Returns:
        List of ``ROUTE=<r> STEP=<id> COMMAND=<cmd>`` lines followed by
        ``DRY_RUN=1``.

    Raises:
        ValueError: If ``route`` is not ``"all"`` or in ``ROUTE_ORDER``.
    """
    if route == "all":
        selected: tuple[str, ...] = ROUTE_ORDER
    elif route in ROUTE_ORDER:
        selected = (route,)
    else:
        raise ValueError(f"unknown route selection: {route}")

    lines: list[str] = []
    for route_name in selected:
        for plan in route_plans(route_name, repo_root):
            for cmd in plan.commands:
                lines.append(f"ROUTE={route_name} STEP={plan.id} COMMAND={shlex.join(cmd.argv)}")
    lines.append("DRY_RUN=1")
    return lines


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for ``scripts.linux_route_probe``.

    Returns:
        Configured ``argparse.ArgumentParser``.
    """
    parser = argparse.ArgumentParser(
        prog="scripts.linux_route_probe",
        description="Probe OQ-P5-01 Linux X11 routes (Docker tt-x11 then WSL2 + Xvfb).",
    )
    parser.add_argument(
        "--route",
        choices=("all", "docker", "wsl2"),
        default="all",
        help="Route(s) to probe in order (default: all).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the ordered step plan and exit without executing any command.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEMO_ROOT / RECORD_DIR_RELATIVE,
        help="Directory to write linux-route-record.json and linux-route-record.md.",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT_DEFAULT,
        help="Repository root bind-mounted into /workspace for Docker step D3.",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    run_step: Callable[[RouteStep], StepOutcome] | None = None,
    record_dir: Path | None = None,
    now: Callable[[], str] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """CLI entry point for the ordered Linux X11 route probe.

    Args:
        argv: Optional CLI argument list; defaults to ``sys.argv[1:]``.
        run_step: Optional injectable step runner.
        record_dir: Optional override for the record output directory.
        now: Optional UTC timestamp callable.
        stdout: Optional stdout stream; defaults to ``sys.stdout``.
        stderr: Optional stderr stream; defaults to ``sys.stderr``.

    Returns:
        ``0`` on dry-run or when the record is written successfully; ``2`` when
        writing the record fails.
    """
    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr
    args = build_parser().parse_args(list(argv) if argv is not None else None)

    if args.dry_run:
        for line in dry_run_lines(args.route, args.repo_root):
            out.write(f"{line}\n")
        return 0

    selected_routes: tuple[str, ...] = ROUTE_ORDER if args.route == "all" else (args.route,)
    probe = LinuxRouteProbe(
        run_step=run_step,
        repo_root=args.repo_root,
        now=now,
        stdout=out,
    )
    record = probe.probe(routes=selected_routes)
    out.write(f"AC7={record.ac7_verdict}\n")
    target_dir = args.output_dir if record_dir is None else Path(record_dir)
    try:
        write_linux_route_record(record, target_dir)
    except OSError as exc:
        err.write(f"harness: LinuxRouteProbe(write_failed): {exc}\n")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
