"""Enablement configuration (I-6). Stdlib only: dataclasses, ipaddress, urllib.parse."""

from __future__ import annotations

import ipaddress
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

DEFAULT_MCP_HOST: str = "127.0.0.1"
DEFAULT_MCP_PORT: int = 0
MIN_PORT: int = 0
MAX_PORT: int = 65535
ALLOWED_WS_SCHEMES: tuple[str, ...] = ("ws", "wss")
ENV_TTIC_ENABLED: str = "TAKETURN_ENABLED"
ENV_TTIC_URL: str = "TAKETURN_TTIC_URL"
ENV_TTIC_TOKEN: str = "TAKETURN_TTIC_TOKEN"
ENV_TTIC_SESSION: str = "TAKETURN_TTIC_SESSION"
ENV_MCP_ENABLED: str = "FAVUR2048_MCP"
ENV_MCP_HOST: str = "FAVUR2048_MCP_HOST"
ENV_MCP_PORT: str = "FAVUR2048_MCP_PORT"
ENV_ALLOW_NON_LOOPBACK: str = "TAKETURN_ALLOW_NON_LOOPBACK"
ENV_RUN_SEED: str = "TAKETURN_RUN_SEED"
MAX_RUN_SEED: int = 4294967295


class RunSeedError(ValueError):
    """Refusal raised when ``TAKETURN_RUN_SEED`` is non-empty and malformed or out of range."""


@dataclass(frozen=True)
class ConfigError(Exception):
    """Configuration refusal naming the variable and rule; never holds the token."""

    reason: str

    def __str__(self) -> str:
        """Return the reason unchanged."""
        return self.reason

    def __repr__(self) -> str:
        """Return ConfigError(reason=<reason>)."""
        return "ConfigError(reason=" + self.reason + ")"


def is_loopback_host(host: object) -> bool:
    """Classify a host string as loopback without any name resolution."""
    if not isinstance(host, str):
        return False
    stripped = host.strip()
    if not stripped:
        return False
    candidate = stripped
    if candidate.startswith("[") and candidate.endswith("]"):
        candidate = candidate[1:-1]
    if candidate.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(candidate).is_loopback
    except ValueError:
        return False


def _parse_flag(environ: Mapping[str, str], name: str, default: bool = False) -> bool:
    """Parse one boolean flag: absent -> default, '1' True, '0' False, else ConfigError."""
    if name not in environ:
        return default
    value = environ[name]
    if value == "1":
        return True
    if value == "0":
        return False
    raise ConfigError(name + ': expected "1" or "0"')


def _parse_port(environ: Mapping[str, str], name: str, default: int) -> int:
    """Parse a port string as base-10 int in 0..65535."""
    if name not in environ:
        return default
    value = environ[name]
    try:
        port = int(value, 10)
    except ValueError:
        raise ConfigError(name + ": expected an integer in 0..65535") from None
    if port < MIN_PORT or port > MAX_PORT:
        raise ConfigError(name + ": expected an integer in 0..65535")
    return port


def _split_ws_url(url: str) -> tuple[str, str | None]:
    """Split a TTIC URL into (scheme, hostname) via urlsplit."""
    parsed = urlsplit(url)
    return (parsed.scheme.lower(), parsed.hostname)


def _single_line(text: str) -> str:
    """Collapse CR/LF into spaces so refusal messages stay on a single line."""
    return text.replace("\r", " ").replace("\n", " ")


def parse_run_seed(environ: Mapping[str, str]) -> int | None:
    """Parse the optional non-negative decimal integer run seed from ``environ``.

    Args:
        environ: Environment mapping to inspect for :data:`ENV_RUN_SEED`.

    Returns:
        Non-negative integer seed in ``0..MAX_RUN_SEED`` when present and
        non-empty, or ``None`` when absent or empty/whitespace-only.

    Raises:
        RunSeedError: If ``TAKETURN_RUN_SEED`` is non-empty and not a decimal
            integer in ``0..MAX_RUN_SEED``.
    """
    if ENV_RUN_SEED not in environ:
        return None
    raw = environ[ENV_RUN_SEED]
    if not isinstance(raw, str):
        raise RunSeedError(
            f"{ENV_RUN_SEED} must be a decimal integer in 0..{MAX_RUN_SEED} "
            f"(got {_single_line(repr(raw))})"
        )
    stripped = raw.strip()
    if not stripped:
        return None
    if not (stripped.isascii() and stripped.isdigit()):
        raise RunSeedError(
            f"{ENV_RUN_SEED} must be a decimal integer in 0..{MAX_RUN_SEED} "
            f"(got '{_single_line(raw)}')"
        )
    value = int(stripped, 10)
    if value > MAX_RUN_SEED:
        raise RunSeedError(
            f"{ENV_RUN_SEED} must be a decimal integer in 0..{MAX_RUN_SEED} "
            f"(got '{_single_line(raw)}')"
        )
    return value


@dataclass(frozen=True)
class InstrumentationConfig:
    """Frozen validated enablement configuration."""

    ttic_enabled: bool = False
    ttic_url: str | None = None
    ttic_token: str | None = None
    ttic_session: str | None = None
    mcp_enabled: bool = False
    mcp_host: str = DEFAULT_MCP_HOST
    mcp_port: int = DEFAULT_MCP_PORT
    allow_non_loopback: bool = False

    @property
    def enabled(self) -> bool:
        """Return True when either endpoint is enabled.

        Returns:
            True when either provider is enabled, otherwise False.
        """
        return self.ttic_enabled or self.mcp_enabled

    def __repr__(self) -> str:
        """Render fields in declaration order, masking the token as ***."""
        token_part = "ttic_token=None" if self.ttic_token is None else "ttic_token='***'"
        parts = [
            "ttic_enabled=" + repr(self.ttic_enabled),
            "ttic_url=" + repr(self.ttic_url),
            token_part,
            "ttic_session=" + repr(self.ttic_session),
            "mcp_enabled=" + repr(self.mcp_enabled),
            "mcp_host=" + repr(self.mcp_host),
            "mcp_port=" + repr(self.mcp_port),
            "allow_non_loopback=" + repr(self.allow_non_loopback),
        ]
        return "InstrumentationConfig(" + ", ".join(parts) + ")"

    def __str__(self) -> str:
        """Delegate to __repr__ (masked)."""
        return self.__repr__()

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> InstrumentationConfig:
        """Build a validated config from an environment mapping."""
        ttic_enabled = _parse_flag(environ, ENV_TTIC_ENABLED, default=False)
        mcp_enabled = _parse_flag(environ, ENV_MCP_ENABLED, default=False)
        allow_non_loopback = _parse_flag(environ, ENV_ALLOW_NON_LOOPBACK, default=False)
        mcp_port = _parse_port(environ, ENV_MCP_PORT, default=DEFAULT_MCP_PORT)
        mcp_host = environ.get(ENV_MCP_HOST, DEFAULT_MCP_HOST)
        if mcp_host.strip() == "":
            mcp_host = DEFAULT_MCP_HOST
        if mcp_enabled and not is_loopback_host(mcp_host):
            raise ConfigError(
                ENV_MCP_HOST
                + ": must be a loopback host (the non-loopback override does not apply to MCP)"
            )
        ttic_url = environ.get(ENV_TTIC_URL)
        ttic_token = environ.get(ENV_TTIC_TOKEN)
        ttic_session = environ.get(ENV_TTIC_SESSION)
        if ttic_enabled:
            if ttic_url is None or ttic_url.strip() == "":
                raise ConfigError(ENV_TTIC_URL + ": required when " + ENV_TTIC_ENABLED + "=1")
            try:
                scheme, hostname = _split_ws_url(ttic_url)
            except ValueError:
                raise ConfigError(ENV_TTIC_URL + ": missing host") from None
            if scheme not in ALLOWED_WS_SCHEMES:
                raise ConfigError(ENV_TTIC_URL + ": scheme must be ws or wss")
            if hostname is None or hostname.strip() == "":
                raise ConfigError(ENV_TTIC_URL + ": missing host")
            if ttic_token is None or ttic_token.strip() == "":
                raise ConfigError(
                    ENV_TTIC_TOKEN + ": required and non-empty when " + ENV_TTIC_ENABLED + "=1"
                )
            if not is_loopback_host(hostname) and not allow_non_loopback:
                raise ConfigError(
                    ENV_TTIC_URL + ": host must be loopback unless " + ENV_ALLOW_NON_LOOPBACK + "=1"
                )
        return cls(
            ttic_enabled=ttic_enabled,
            ttic_url=ttic_url,
            ttic_token=ttic_token,
            ttic_session=ttic_session,
            mcp_enabled=mcp_enabled,
            mcp_host=mcp_host,
            mcp_port=mcp_port,
            allow_non_loopback=allow_non_loopback,
        )
