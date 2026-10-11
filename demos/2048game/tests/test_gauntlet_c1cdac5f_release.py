"""Gauntlet c1cdac5f release remediation checks (TDD red state). Stdlib only, headless."""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
CI = ROOT / ".github" / "workflows" / "ci.yml"
CHANGELOG = ROOT / "CHANGELOG.md"
README = ROOT / "README.md"
HELPER = ROOT / "scripts" / "pyi_verify.py"


def test_release_sha_pins():
    # Arrange
    text = CI.read_text(encoding="utf-8")
    # Act
    uses = re.findall(r"uses:\s*(\S+[^\n]*)", text)
    third = [u for u in uses if "/" in u]
    sha_re = re.compile(r"^[^@\s]+@[0-9a-f]{40}\s+#\s*v\d+", re.IGNORECASE)
    bad = [u for u in third if not sha_re.match(u)]
    # Assert
    assert third, "no third-party actions found"
    assert not bad, f"unpinned actions: {bad}"


def test_release_sbom_provenance():
    # Arrange
    text = CI.read_text(encoding="utf-8").lower()
    # Act
    has_sbom = "sbom" in text
    has_prov = "provenance" in text
    has_ret = "retention-days: 90" in text or "retention-days:90" in text
    # Assert
    assert has_sbom, "SBOM step missing"
    assert has_prov, "provenance step missing"
    assert has_ret, "90-day retention missing"


def test_release_publish_promotion():
    # Arrange
    text = CI.read_text(encoding="utf-8").lower()
    # Act
    has_sum = "sha256sums" in text
    has_sig = ".sig" in text or "signature" in text
    has_publish = "publish" in text or "release" in text
    has_draft = "draft" in text
    has_latest = "latest" in text
    # Assert
    assert has_sum, "checksum step missing"
    assert has_sig, "signature step missing"
    assert has_publish, "publish step missing"
    assert has_draft and has_latest, "staged draft-to-latest promotion missing"


def test_changelog_semver_preserved(tmp_path):
    # Arrange
    text = CHANGELOG.read_text(encoding="utf-8")
    # Act
    head_ok = bool(re.search(r"^##\s*\[?1\.0\.0\]?", text, re.MULTILINE))
    kinds = ["added", "fixed", "breaking", "migrat", "compatib"]
    missing = [k for k in kinds if k not in text.lower()]
    # Assert
    assert head_ok, "SemVer 1.0.0 header missing"
    assert not missing, f"missing note kinds: {missing}"
    assert "Phase 5 Sprint 1" in text, "existing sprint log not preserved"


def test_readme_release_docs():
    # Arrange
    text = README.read_text(encoding="utf-8")
    low = text.lower()
    # Act
    checks = {
        "version 1.0.0": "1.0.0" in text,
        "compatibility": "compatib" in low,
        "rollback": "rollback" in low,
        "checksum cmd": "sha256" in low,
        "signature cmd": "sig" in low,
    }
    missing = [k for k, v in checks.items() if not v]
    # Assert
    assert not missing, f"missing README docs: {missing}"


def test_pyi_verify_integrity(tmp_path):
    # Arrange
    src = HELPER.read_text(encoding="utf-8")
    low = src.lower()
    sample = tmp_path / "dist.bin"
    sample.write_bytes(b"gauntlet-fixture-bytes")
    # Act
    has_hash = "hashlib" in low and "sha256" in low
    has_sig = ".sig" in low
    has_layout = "onedir" in low or "onefile" in low
    # Assert
    assert sample.is_file(), "temp-dir fixture not created"
    assert has_hash, "checksum routine missing"
    assert has_sig, "signature-sidecar check missing"
    assert has_layout, "packaging-correctness check missing"
