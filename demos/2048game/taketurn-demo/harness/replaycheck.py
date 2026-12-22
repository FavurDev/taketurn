"""In-memory semantic payload comparison for TakeTurn replay run packages (ADR-508).

Compares ``get_state`` instrument step payloads between an original run package
and a linked replay run package using the public RFC 6901 pointer resolver
``taketurn.regression.resolve_pointer``. Never reads package files from disk.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from taketurn.regression import resolve_pointer

ABSENT: str = "<absent>"
GET_STATE_TOOL: str = "get_state"
STRUCTURED_KEY: str = "structured"


class _OperationLike(Protocol):
    """Structural protocol for a packaged operation."""

    @property
    def operation_id(self) -> str: ...

    @property
    def args(self) -> Mapping[str, object]: ...


class _StepLike(Protocol):
    """Structural protocol for a recorded sequence step result."""

    @property
    def index(self) -> int: ...

    @property
    def family(self) -> str: ...

    @property
    def verb(self) -> str: ...

    @property
    def operation_id(self) -> str: ...

    @property
    def value(self) -> object: ...


class _RunPackageLike(Protocol):
    """Structural protocol for an already-loaded TakeTurn RunPackage."""

    @property
    def run_id(self) -> str: ...

    @property
    def source_run_id(self) -> str | None: ...

    @property
    def operations(self) -> Sequence[_OperationLike]: ...

    @property
    def steps(self) -> Sequence[_StepLike]: ...


def _operation_names(package: _RunPackageLike) -> dict[str, str]:
    """Build an ``operation_id -> tool name`` lookup from ``package.operations``."""
    names: dict[str, str] = {}
    for operation in package.operations:
        args = operation.args
        name = args.get("name") if isinstance(args, Mapping) else None
        if isinstance(name, str):
            names[operation.operation_id] = name
    return names


def _get_state_steps(
    package: _RunPackageLike,
    names: Mapping[str, str],
) -> list[_StepLike]:
    """Return all ``get_state`` instrument call steps in step order."""
    return [
        step
        for step in package.steps
        if step.family == "instrument"
        and step.verb == "call"
        and names.get(step.operation_id) == GET_STATE_TOOL
    ]


def _is_valid_rfc6901_pointer(pointer: object) -> bool:
    """Return True iff ``pointer`` is a syntactically valid RFC 6901 JSON Pointer."""
    if not isinstance(pointer, str):
        return False
    if pointer == "":
        return True
    if not pointer.startswith("/"):
        return False
    index = 0
    length = len(pointer)
    while index < length:
        if pointer[index] == "~":
            if index + 1 >= length or pointer[index + 1] not in ("0", "1"):
                return False
            index += 2
        else:
            index += 1
    return True


def _resolve_step_pointer(step_value: object, pointer: str) -> object:
    """Resolve ``pointer`` against ``step_value``, defaulting into ``/structured`` when present."""
    if (
        isinstance(pointer, str)
        and isinstance(step_value, Mapping)
        and STRUCTURED_KEY in step_value
    ):
        if pointer == "" or pointer.startswith(f"/{STRUCTURED_KEY}"):
            candidate = pointer
        else:
            candidate = f"/{STRUCTURED_KEY}{pointer}"
    else:
        candidate = pointer
    return resolve_pointer(step_value, candidate)


def _mask_leaf(
    value: object,
    redact: Callable[[str], str] | None,
) -> object:
    """Recursively mask string leaves in a JSON-compatible divergence payload."""
    if isinstance(value, str):
        if redact is not None:
            return redact(value)
        from harness.secret_scan import mask_value

        return mask_value(value)
    if isinstance(value, (list, tuple)):
        return [_mask_leaf(item, redact) for item in value]
    if isinstance(value, dict):
        return {key: _mask_leaf(item, redact) for key, item in value.items()}
    return value


@dataclass(frozen=True)
class PayloadComparison:
    """Frozen result of comparing ``get_state`` payloads between two linked packages.

    Note:
        The dataclass is frozen, while each entry in ``divergences`` is a plain
        dictionary with keys ``step``, ``pointer``, ``expected``, ``actual``.
        Count-level divergences (``step_count_mismatch`` and
        ``no_comparable_steps``) additionally carry a ``reason`` key and use
        ``step=None`` and ``pointer=None``.
    """

    original_run_id: str
    replay_run_id: str
    compared_steps: tuple[int, ...]
    pointers: tuple[str, ...]
    divergences: tuple[dict[str, object], ...]
    equal: bool

    def to_dict(
        self,
        *,
        redact: Callable[[str], str] | None = None,
    ) -> dict[str, object]:
        """Serialize the comparison to a JSON-ready dictionary with masked string leaves.

        Args:
            redact: Optional callable applied to string leaves in divergence
                ``expected`` and ``actual`` values. Defaults to
                :func:`harness.secret_scan.mask_value`.

        Returns:
            Ordered dictionary suitable for ``json.dumps``. Each divergence
            entry forwards the optional ``reason`` key when present.
        """
        masked_divergences: list[dict[str, object]] = []
        for divergence in self.divergences:
            entry: dict[str, object] = {
                "step": divergence["step"],
                "pointer": divergence["pointer"],
                "expected": _mask_leaf(divergence["expected"], redact),
                "actual": _mask_leaf(divergence["actual"], redact),
            }
            if "reason" in divergence:
                entry["reason"] = divergence["reason"]
            masked_divergences.append(entry)
        return {
            "original_run_id": self.original_run_id,
            "replay_run_id": self.replay_run_id,
            "compared_steps": list(self.compared_steps),
            "pointers": list(self.pointers),
            "divergences": masked_divergences,
            "equal": self.equal,
        }


def compare_payloads(
    original: _RunPackageLike,
    replay: _RunPackageLike,
    *,
    pointers: Sequence[str],
) -> PayloadComparison:
    """Compare ``get_state`` step payloads of a replay package against its original.

    Args:
        original: Already-loaded original ``RunPackage``.
        replay: Already-loaded replay ``RunPackage`` linked via ``source_run_id``.
        pointers: RFC 6901 JSON pointers to compare at each paired ``get_state`` step.

    Returns:
        Frozen :class:`PayloadComparison` summarizing compared steps and divergences.

    Raises:
        ValueError: If ``replay.source_run_id`` is ``None`` or does not match
            ``original.run_id``, or if any pointer is not a syntactically valid
            RFC 6901 JSON Pointer (raised as ``invalid pointer: ...`` before
            any comparison).
        KeyError: If a pointer resolves on neither side of a compared step pair.
    """
    if replay.source_run_id is None or replay.source_run_id != original.run_id:
        raise ValueError(
            f"replay package {replay.run_id!r} has source_run_id={replay.source_run_id!r}, "
            f"expected {original.run_id!r}"
        )

    pointer_list = tuple(pointers)
    for pointer in pointer_list:
        if not _is_valid_rfc6901_pointer(pointer):
            raise ValueError(f"invalid pointer: {pointer}")

    original_steps = _get_state_steps(original, _operation_names(original))
    replay_steps = _get_state_steps(replay, _operation_names(replay))

    if len(original_steps) == 0 or len(replay_steps) == 0:
        return PayloadComparison(
            original_run_id=original.run_id,
            replay_run_id=replay.run_id,
            compared_steps=(),
            pointers=pointer_list,
            divergences=(
                {
                    "step": None,
                    "pointer": None,
                    "reason": "no_comparable_steps",
                    "expected": len(original_steps),
                    "actual": len(replay_steps),
                },
            ),
            equal=False,
        )

    pair_count = min(len(original_steps), len(replay_steps))
    compared_steps: list[int] = []
    divergences: list[dict[str, object]] = []

    for pos in range(pair_count):
        original_step = original_steps[pos]
        replay_step = replay_steps[pos]
        compared_steps.append(original_step.index)

        for pointer in pointer_list:
            try:
                expected: object = _resolve_step_pointer(original_step.value, pointer)
                original_present = True
            except KeyError:
                expected = ABSENT
                original_present = False

            try:
                actual: object = _resolve_step_pointer(replay_step.value, pointer)
                replay_present = True
            except KeyError:
                actual = ABSENT
                replay_present = False

            if not original_present and not replay_present:
                raise KeyError(pointer)

            if not original_present or not replay_present or expected != actual:
                divergences.append(
                    {
                        "step": original_step.index,
                        "pointer": pointer,
                        "expected": expected,
                        "actual": actual,
                    }
                )

    if len(original_steps) != len(replay_steps):
        divergences.append(
            {
                "step": None,
                "pointer": None,
                "reason": "step_count_mismatch",
                "expected": len(original_steps),
                "actual": len(replay_steps),
            }
        )

    return PayloadComparison(
        original_run_id=original.run_id,
        replay_run_id=replay.run_id,
        compared_steps=tuple(compared_steps),
        pointers=pointer_list,
        divergences=tuple(divergences),
        equal=len(divergences) == 0,
    )
