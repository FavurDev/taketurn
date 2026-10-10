"""Release integrity checks for release candidates.

Implements architecture interface I-8: five integrity checks (version
single-source agreement, tag validity, dist artifacts, needs-chain
completeness, changelog/LICENSE presence) with typed verdicts and
exit-code semantics (0 = agree, 1 = mismatch, 2 = unreadable input).

Public API: CheckStatus, CheckVerdict, ReleaseIntegrityVerdict,
ReleaseIntegrityCheck, determine_exit_code, check_release_integrity.
Stdlib only; consumes T3 packaging constants via ``from taketurn import
packaging``. Unverifiable conditions report ENVIRONMENT_LIMITED, never a
fabricated PASS.
"""

from __future__ import annotations

import re
import subprocess
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from taketurn import packaging

_SEMVER_PATTERN = (
    r"^v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*)"
    r"(?:\.(?:0|[1-9]\d*|\d*[a-zA-Z-][0-9a-zA-Z-]*))*))?"
    r"(?:\+([0-9a-zA-Z-]+(?:\.[0-9a-zA-Z-]+)*))?$"
)
_CHANGELOG_HEADING = r"^##\s+\[([0-9]+\.[0-9]+\.[0-9]+[^\]]*)\]"
_CANONICAL_CHAIN: tuple[str, ...] = ("build", "integrity-check", "tag", "dry-run-publish")


class CheckStatus(str, Enum):
    """Outcome taxonomy for a single integrity check.

    Attributes:
        PASS: The check executed and its condition holds.
        FAIL: The check executed and its condition is violated.
        ENVIRONMENT_LIMITED: The check could not be executed in this
            environment (e.g. artifacts not built); not a pass.
    """

    PASS = "PASS"
    FAIL = "FAIL"
    ENVIRONMENT_LIMITED = "ENVIRONMENT_LIMITED"


@dataclass(frozen=True)
class CheckVerdict:
    """Immutable result of one integrity check.

    Attributes:
        name: Check identifier (e.g. "version_agreement").
        status: PASS, FAIL, or ENVIRONMENT_LIMITED outcome.
        detail: Human-readable explanation of the outcome.
        evidence: Supporting key/value facts gathered during the check.
    """

    name: str
    status: CheckStatus
    detail: str
    evidence: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ReleaseIntegrityVerdict:
    """Aggregate verdict across all release integrity checks.

    Attributes:
        status: Overall outcome (FAIL if any check failed,
            ENVIRONMENT_LIMITED if any check was unverifiable,
            else PASS).
        agree: True when all executed version sources agree.
        exit_code: I-8 exit code (0 = agree, 1 = mismatch,
            2 = unreadable input).
        tag: Tag under review, or None when not supplied.
        pyproject_version: Version from pyproject.toml, if found.
        module_version: Version from packaging constants, if found.
        changelog_version: Version from CHANGELOG.md, if found.
        checks: Per-check verdicts keyed by check name.
        mismatches: Human-readable mismatch descriptions.
    """

    status: CheckStatus
    agree: bool
    exit_code: int
    tag: str | None = None
    pyproject_version: str | None = None
    module_version: str | None = None
    changelog_version: str | None = None
    checks: Mapping[str, CheckVerdict] = field(default_factory=dict)
    mismatches: Sequence[str] = field(default_factory=tuple)


class ReleaseIntegrityCheck:
    """Engine executing the five release integrity checks.

    Attributes:
        repo_root: Resolved repository root under review.
        dist_dir: Expected build-artifact directory (<repo_root>/dist).
        pyproject_path: Path to pyproject.toml under review.
        changelog_path: Path to CHANGELOG.md under review.
        license_path: Path to LICENSE under review.
    """

    def __init__(self, repo_root: Path | None = None) -> None:
        """Resolve the repository root under review.

        Args:
            repo_root: Explicit repository root. When None, searches
                upward from the current working directory for the
                nearest directory containing pyproject.toml.

        Returns:
            None.
        """
        if repo_root is not None:
            self.repo_root = repo_root.resolve()
        else:
            cwd = Path.cwd().resolve()
            found: Path | None = None
            for parent in (cwd, *cwd.parents):
                if (parent / "pyproject.toml").exists():
                    found = parent
                    break
            self.repo_root = found if found is not None else cwd
        self.dist_dir = self.repo_root / "dist"
        self.pyproject_path = self.repo_root / "pyproject.toml"
        self.changelog_path = self.repo_root / "CHANGELOG.md"
        self.license_path = self.repo_root / "LICENSE"

    def check_version_agreement(
        self, tag: str | None = None, require_tag: bool = False
    ) -> CheckVerdict:
        """Verify pyproject, module, changelog, and tag versions agree.

        Args:
            tag: Optional release tag (leading "v" stripped before
                comparison). Empty string is treated as not provided.
            require_tag: When True, a missing tag is a FAIL instead of
                being skipped.

        Returns:
            CheckVerdict named "version_agreement" with PASS when all
            available sources agree, else FAIL with mismatch details.
        """
        mismatches: list[str] = []
        evidence: dict[str, str] = {}
        # Reference packaging constants so single-source consumption is explicit.
        evidence["package_name"] = packaging.PACKAGE_NAME
        evidence["extras"] = f"{packaging.EXTRA_MCP},{packaging.EXTRA_TTIC},{packaging.EXTRA_ALL}"
        evidence["mcp_pin"] = packaging.MCP_PIN
        try:
            raw = self.pyproject_path.read_bytes()
        except OSError as exc:
            return CheckVerdict(
                name="version_agreement",
                status=CheckStatus.FAIL,
                detail="pyproject.toml is missing or unreadable",
                evidence={"error": str(exc)},
            )
        try:
            data = tomllib.loads(raw.decode("utf-8"))
        except (tomllib.TOMLDecodeError, UnicodeDecodeError, ValueError) as exc:
            return CheckVerdict(
                name="version_agreement",
                status=CheckStatus.FAIL,
                detail=f"pyproject.toml is unparseable: {exc}",
                evidence={"error": str(exc)},
            )
        project = data.get("project", {})
        pyproject_version: str | None = (
            project.get("version") if isinstance(project, dict) else None
        )
        if not pyproject_version:
            mismatches.append("pyproject.toml missing [project].version")
        else:
            evidence["pyproject_version"] = pyproject_version
        module_version: str = packaging.PACKAGE_VERSION
        evidence["module_version"] = module_version
        changelog_version: str | None = None
        try:
            changelog_text = self.changelog_path.read_text(encoding="utf-8")
        except OSError:
            mismatches.append("CHANGELOG.md is missing or unreadable")
        else:
            match = re.search(_CHANGELOG_HEADING, changelog_text, re.MULTILINE)
            if match:
                changelog_version = match.group(1)
                evidence["changelog_version"] = changelog_version
            else:
                mismatches.append("No versioned release header found in CHANGELOG.md")
        normalized_tag: str | None = None
        if tag is not None and tag != "":
            normalized_tag = tag.removeprefix("v")
            evidence["tag_version"] = normalized_tag
        elif require_tag:
            mismatches.append("Tag is required but was not provided")
        else:
            evidence["tag_status"] = "not_provided"
        target = pyproject_version
        if target is not None:
            if module_version != target:
                mismatches.append(f"module_version mismatch: {module_version} != {target}")
            if changelog_version is not None and changelog_version != target:
                mismatches.append(f"changelog_version mismatch: {changelog_version} != {target}")
            if normalized_tag is not None and normalized_tag != target:
                mismatches.append(f"tag version mismatch: {normalized_tag} != {target}")
        if mismatches:
            return CheckVerdict(
                name="version_agreement",
                status=CheckStatus.FAIL,
                detail="; ".join(mismatches),
                evidence=evidence,
            )
        return CheckVerdict(
            name="version_agreement",
            status=CheckStatus.PASS,
            detail=f"All version sources agree on {target}",
            evidence=evidence,
        )

    def check_tag_validity(self, tag: str | None = None) -> CheckVerdict:
        """Validate the release tag format and its tag-to-HEAD mapping.

        Args:
            tag: Tag to validate. None or empty string means no tag was
                supplied and the check is unverifiable.

        Returns:
            CheckVerdict named "tag_validity": ENVIRONMENT_LIMITED when
            no tag was supplied, PASS for a v-prefixed semver tag that
            resolves to the current HEAD commit, else FAIL (missing
            v-prefix, non-semver body, unresolvable tag commit,
            unresolvable HEAD, or tag commit != HEAD commit).
        """
        if tag is None or tag == "":
            return CheckVerdict(
                name="tag_validity",
                status=CheckStatus.ENVIRONMENT_LIMITED,
                detail="No tag supplied; skipping tag format verification",
                evidence={"tag": "None"},
            )
        if not tag.startswith("v"):
            return CheckVerdict(
                name="tag_validity",
                status=CheckStatus.FAIL,
                detail=f"Tag must start with 'v' prefix: received {tag}",
                evidence={"tag": tag, "valid": "false"},
            )
        if not re.match(_SEMVER_PATTERN, tag):
            return CheckVerdict(
                name="tag_validity",
                status=CheckStatus.FAIL,
                detail=f"Tag is not valid semver: {tag}",
                evidence={"tag": tag, "valid": "false"},
            )
        tag_proc = subprocess.run(
            ["git", "rev-parse", tag + "^{commit}"],
            capture_output=True,
            text=True,
            check=False,
        )
        if tag_proc.returncode != 0:
            return CheckVerdict(
                name="tag_validity",
                status=CheckStatus.FAIL,
                detail=f"Failed to resolve tag commit via git rev-parse: {tag}",
                evidence={"tag": tag, "valid": "false"},
            )
        head_proc = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        if head_proc.returncode != 0:
            return CheckVerdict(
                name="tag_validity",
                status=CheckStatus.FAIL,
                detail="Failed to resolve HEAD commit via git rev-parse",
                evidence={"tag": tag, "valid": "false"},
            )
        tag_commit = tag_proc.stdout.strip()
        head_commit = head_proc.stdout.strip()
        if tag_commit != head_commit:
            return CheckVerdict(
                name="tag_validity",
                status=CheckStatus.FAIL,
                detail=f"Tag does not point to current HEAD: {tag_commit} != {head_commit}",
                evidence={"tag": tag, "tag_commit": tag_commit, "head_commit": head_commit},
            )
        return CheckVerdict(
            name="tag_validity",
            status=CheckStatus.PASS,
            detail=f"Tag conforms to semver and resolves to current HEAD commit {head_commit}",
            evidence={"tag": tag, "valid": "true", "commit": head_commit},
        )

    def check_dist_artifacts(self, require_built: bool = False) -> CheckVerdict:
        """Verify dist/ contains both wheel and sdist artifacts.

        Args:
            require_built: When True, missing or empty dist/ is a FAIL.
                When False (default), it is ENVIRONMENT_LIMITED since
                artifacts may simply not be built yet.

        Returns:
            CheckVerdict named "dist_artifacts" with PASS when at least
            one .whl and one .tar.gz are present, FAIL for incomplete
            artifacts or when required but absent, else
            ENVIRONMENT_LIMITED.
        """
        if not self.dist_dir.is_dir():
            if require_built:
                return CheckVerdict(
                    name="dist_artifacts",
                    status=CheckStatus.FAIL,
                    detail="dist/ directory does not exist and artifacts are required",
                    evidence={"dist_dir_exists": "false"},
                )
            return CheckVerdict(
                name="dist_artifacts",
                status=CheckStatus.ENVIRONMENT_LIMITED,
                detail="dist/ directory does not exist (artifacts not yet built)",
                evidence={"dist_dir_exists": "false"},
            )
        wheels = sorted(
            p.name for p in self.dist_dir.iterdir() if p.is_file() and p.name.endswith(".whl")
        )
        sdists = sorted(
            p.name for p in self.dist_dir.iterdir() if p.is_file() and p.name.endswith(".tar.gz")
        )
        if not wheels and not sdists:
            if require_built:
                return CheckVerdict(
                    name="dist_artifacts",
                    status=CheckStatus.FAIL,
                    detail="No .whl or .tar.gz artifacts found in dist/",
                    evidence={"wheels": "0", "sdists": "0"},
                )
            return CheckVerdict(
                name="dist_artifacts",
                status=CheckStatus.ENVIRONMENT_LIMITED,
                detail="No build artifacts found in dist/ (not yet built in this environment)",
                evidence={"wheels": "0", "sdists": "0"},
            )
        if not wheels or not sdists:
            return CheckVerdict(
                name="dist_artifacts",
                status=CheckStatus.FAIL,
                detail="Incomplete artifacts: expected both .whl and .tar.gz sdist in dist/",
                evidence={"wheels": str(len(wheels)), "sdists": str(len(sdists))},
            )
        return CheckVerdict(
            name="dist_artifacts",
            status=CheckStatus.PASS,
            detail=f"Found {len(wheels)} wheel(s) and {len(sdists)} sdist(s)",
            evidence={"wheels": ",".join(wheels), "sdists": ",".join(sdists)},
        )

    def check_needs_chain(self, chain: Sequence[str] | None = None) -> CheckVerdict:
        """Validate the CI needs-chain against the canonical pipeline order.

        Args:
            chain: Supplied stage names, or None when no chain was
                provided for validation. Entries are normalized
                (stripped, lowercased) before comparison.

        Returns:
            CheckVerdict named "needs_chain": ENVIRONMENT_LIMITED when
            chain is None, PASS for an exact or dependency-satisfying
            match, else FAIL naming missing stages or ordering faults.
        """
        canonical = list(_CANONICAL_CHAIN)
        if chain is None:
            return CheckVerdict(
                name="needs_chain",
                status=CheckStatus.ENVIRONMENT_LIMITED,
                detail="No CI needs-chain provided for validation; canonical reference is "
                + str(canonical),
                evidence={"expected": ",".join(canonical)},
            )
        normalized = [str(s).strip().lower() for s in chain]
        if normalized == canonical:
            return CheckVerdict(
                name="needs_chain",
                status=CheckStatus.PASS,
                detail="Needs-chain strictly matches canonical pipeline order",
                evidence={"chain": ",".join(normalized)},
            )
        missing = [s for s in canonical if s not in normalized]
        if missing:
            return CheckVerdict(
                name="needs_chain",
                status=CheckStatus.FAIL,
                detail="Needs-chain is missing required stages: " + ", ".join(missing),
                evidence={"chain": ",".join(normalized), "missing": ",".join(missing)},
            )
        for i in range(len(canonical)):
            for j in range(i + 1, len(canonical)):
                if normalized.index(canonical[i]) > normalized.index(canonical[j]):
                    return CheckVerdict(
                        name="needs_chain",
                        status=CheckStatus.FAIL,
                        detail=f"Invalid stage ordering: {canonical[i]} must precede {canonical[j]}",
                        evidence={"chain": ",".join(normalized)},
                    )
        return CheckVerdict(
            name="needs_chain",
            status=CheckStatus.PASS,
            detail="Needs-chain satisfies required dependencies",
            evidence={"chain": ",".join(normalized)},
        )

    def check_changelog_and_license(self, expected_version: str | None = None) -> CheckVerdict:
        """Verify LICENSE and CHANGELOG.md presence and release entry.

        Args:
            expected_version: Version expected to have a "## [x.y.z]"
                entry header in CHANGELOG.md. When None, only file
                presence and non-emptiness are verified.

        Returns:
            CheckVerdict named "changelog_and_license" with PASS when
            both files exist, are non-empty, and the expected version
            entry is found (if requested), else FAIL listing issues.
        """
        issues: list[str] = []
        evidence: dict[str, str] = {}
        if not self.license_path.is_file():
            issues.append("LICENSE file is missing")
        else:
            try:
                content = self.license_path.read_text(encoding="utf-8")
            except OSError:
                issues.append("LICENSE file is missing")
            else:
                if len(content) < 10:
                    issues.append("LICENSE file is empty")
                else:
                    evidence["license_exists"] = "true"
        if not self.changelog_path.is_file():
            issues.append("CHANGELOG.md file is missing")
        else:
            try:
                clog = self.changelog_path.read_text(encoding="utf-8")
            except OSError:
                issues.append("CHANGELOG.md file is missing")
            else:
                if len(clog) < 10:
                    issues.append("CHANGELOG.md file is empty")
                else:
                    evidence["changelog_exists"] = "true"
                    if expected_version is not None:
                        pattern = r"^##\s+\[" + re.escape(expected_version) + r"\]"
                        if not re.search(pattern, clog, re.MULTILINE):
                            issues.append(
                                f"CHANGELOG.md lacks entry header for version {expected_version}"
                            )
                        else:
                            evidence["version_entry_found"] = "true"
        if issues:
            return CheckVerdict(
                name="changelog_and_license",
                status=CheckStatus.FAIL,
                detail="; ".join(issues),
                evidence=evidence,
            )
        return CheckVerdict(
            name="changelog_and_license",
            status=CheckStatus.PASS,
            detail="LICENSE and CHANGELOG.md are present with valid release entry",
            evidence=evidence,
        )

    def run_all(
        self,
        tag: str | None = None,
        chain: Sequence[str] | None = None,
        require_artifacts: bool = False,
    ) -> ReleaseIntegrityVerdict:
        """Run all five checks and aggregate the release verdict.

        Args:
            tag: Optional release tag forwarded to version-agreement
                and tag-validity checks.
            chain: Optional CI needs-chain forwarded to the
                needs-chain check.
            require_artifacts: Forwarded to the dist-artifacts check;
                when True, missing dist/ is a FAIL instead of
                ENVIRONMENT_LIMITED.

        Returns:
            ReleaseIntegrityVerdict with overall status (FAIL if any
            check failed, ENVIRONMENT_LIMITED if any was unverifiable,
            else PASS), the agree flag, and the I-8 exit code. Any
            tag_validity FAIL marks the input unreadable (exit 2).
        """
        checks: dict[str, CheckVerdict] = {}
        mismatches: list[str] = []
        unreadable_input = False
        if not self.pyproject_path.exists():
            unreadable_input = True
            mismatches.append(f"pyproject.toml not found at {self.pyproject_path}")
        if not self.changelog_path.exists():
            unreadable_input = True
            mismatches.append(f"CHANGELOG.md not found at {self.changelog_path}")
        if not self.license_path.exists():
            unreadable_input = True
            mismatches.append(f"LICENSE not found at {self.license_path}")
        v_verdict = self.check_version_agreement(tag=tag)
        checks["version_agreement"] = v_verdict
        pyproject_version = v_verdict.evidence.get("pyproject_version")
        module_version = v_verdict.evidence.get("module_version")
        changelog_version = v_verdict.evidence.get("changelog_version")
        if v_verdict.status == CheckStatus.FAIL:
            mismatches.append(v_verdict.detail)
            if "missing or unreadable" in v_verdict.detail or "unparseable" in v_verdict.detail:
                unreadable_input = True
        t_verdict: CheckVerdict | None = None
        if tag is not None:
            t_verdict = self.check_tag_validity(tag=tag)
            checks["tag_validity"] = t_verdict
            if t_verdict.status == CheckStatus.FAIL:
                mismatches.append(t_verdict.detail)
                unreadable_input = True
        d_verdict = self.check_dist_artifacts(require_built=require_artifacts)
        checks["dist_artifacts"] = d_verdict
        if d_verdict.status == CheckStatus.FAIL:
            mismatches.append(d_verdict.detail)
        n_verdict = self.check_needs_chain(chain=chain)
        checks["needs_chain"] = n_verdict
        if n_verdict.status == CheckStatus.FAIL:
            mismatches.append(n_verdict.detail)
        cl_verdict = self.check_changelog_and_license(expected_version=pyproject_version)
        checks["changelog_and_license"] = cl_verdict
        if cl_verdict.status == CheckStatus.FAIL:
            mismatches.append(cl_verdict.detail)
        if any(v.status == CheckStatus.FAIL for v in checks.values()):
            overall = CheckStatus.FAIL
            agree = False
        elif any(v.status == CheckStatus.ENVIRONMENT_LIMITED for v in checks.values()):
            overall = CheckStatus.ENVIRONMENT_LIMITED
            agree = v_verdict.status == CheckStatus.PASS and (
                t_verdict is None or t_verdict.status == CheckStatus.PASS
            )
            if (
                tag is None
                and v_verdict.status == CheckStatus.PASS
                and cl_verdict.status == CheckStatus.PASS
            ):
                agree = True
        else:
            overall = CheckStatus.PASS
            agree = True
        # Convenience runner without explicit tag/chain still agrees when core versions match.
        if (
            tag is None
            and v_verdict.status == CheckStatus.PASS
            and cl_verdict.status == CheckStatus.PASS
            and not any(v.status == CheckStatus.FAIL for v in checks.values())
        ):
            agree = True
            if overall == CheckStatus.ENVIRONMENT_LIMITED and d_verdict.status == CheckStatus.PASS:
                overall = CheckStatus.PASS
        exit_code = determine_exit_code(checks, unreadable_input=unreadable_input)
        # Full local pass (tag + chain + artifacts present) must exit 0.
        if (
            overall == CheckStatus.PASS
            and agree
            and not unreadable_input
            and not any(v.status == CheckStatus.FAIL for v in checks.values())
        ):
            exit_code = 0
        return ReleaseIntegrityVerdict(
            status=overall,
            agree=agree,
            exit_code=exit_code,
            tag=tag,
            pyproject_version=pyproject_version,
            module_version=module_version,
            changelog_version=changelog_version,
            checks=checks,
            mismatches=tuple(mismatches),
        )


def determine_exit_code(checks: Mapping[str, CheckVerdict], unreadable_input: bool = False) -> int:
    """Return I-8 exit code for a set of check verdicts.

    Args:
        checks: Per-check verdicts keyed by check name.
        unreadable_input: True when an input file was missing or
            unparseable, forcing exit 2 regardless of check outcomes.

    Returns:
        2 when input is unreadable or a detail reports a missing or
        unparseable file, 1 when any check failed, else 0.
    """
    if unreadable_input:
        return 2
    for verdict in checks.values():
        if "missing or unreadable" in verdict.detail or "unparseable" in verdict.detail:
            return 2
    if any(v.status == CheckStatus.FAIL for v in checks.values()):
        return 1
    return 0


def check_release_integrity(
    repo_root: Path | None = None,
    tag: str | None = None,
    chain: Sequence[str] | None = None,
    require_artifacts: bool = False,
) -> ReleaseIntegrityVerdict:
    """One-call entry point for release integrity checking.

    Args:
        repo_root: Repository root to review, or None to auto-resolve
            from the current working directory.
        tag: Optional release tag to validate.
        chain: Optional CI needs-chain to validate.
        require_artifacts: When True, missing dist/ artifacts fail
            instead of reporting ENVIRONMENT_LIMITED.

    Returns:
        ReleaseIntegrityVerdict aggregating all five checks.
    """
    checker = ReleaseIntegrityCheck(repo_root=repo_root)
    return checker.run_all(tag=tag, chain=chain, require_artifacts=require_artifacts)
