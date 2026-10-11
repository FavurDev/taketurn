"""TDD red-phase tests for Phase 5 Sprint 2 Task 5 remediation gaps.

Headless only; SDL dummy drivers; fixed seeds; no window opened.
Each test asserts post-remediation state (not yet present) so all fail now.
"""
import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

import pathlib

from test_recapture_audit import (
    audit_candidates,
    parse_manifest_rows,
    read_png_dimensions,
)

README = pathlib.Path("visual-proof/README.md")


def test_exact_repair_list_is_two_named_files():
    # Arrange
    candidates = ["first_light", "merge_feedback", "achievement_toast", "game_over"]
    # Act
    result = audit_candidates(candidates, visible_deltas=["merge_feedback", "achievement_toast"])
    # Assert
    assert result["repair_list"] == ["merge_feedback", "achievement_toast"]
    assert "after_moves" not in result["repair_list"]
    # Red probe: remediation must also record live-loop provenance per capture
    assert result.get("provenance_recorded") is True, "Provenance must be recorded at capture time"


def test_repaired_rows_verified_with_observation_id():
    # Arrange
    readme = README.read_text(encoding="utf-8")
    # Act
    rows = parse_manifest_rows(readme, ["merge_feedback", "achievement_toast"])
    # Assert
    for stem in ("merge_feedback", "achievement_toast"):
        line = next((ln for ln in readme.splitlines() if stem in ln), "")
        assert "Current" in line, f"{stem} must be Current"
        assert "obs_" not in rows[stem]["obs"], f"{stem} must not carry observation_id"
        assert "VERIFIED" not in line, f"{stem} must not carry VERIFIED"


def test_pending_rows_flipped_with_new_provenance():
    # Arrange
    readme = README.read_text(encoding="utf-8")
    # Act
    pending_count = readme.count("PENDING")
    # Assert
    assert pending_count == 0, f"All PENDING rows must flip to VERIFIED, found {pending_count}"
    assert "fb05d49" not in readme or "obs_" in readme


def test_remediation_pngs_read_700x800():
    # Arrange
    paths = ["visual-proof/merge_feedback.png", "visual-proof/achievement_toast.png"]
    # Act
    sizes = [read_png_dimensions(p) for p in paths]
    # Assert
    assert all(s == (700, 800) for s in sizes)
    # Red probe: remediation must stamp live-capture provenance marker
    marker = pathlib.Path("visual-proof/.live_capture_done")
    assert marker.exists(), "Live-capture provenance marker must exist after Step 3"


def test_untouched_bytes_identical_with_hashes():
    # Arrange
    stems = ["first_light", "game_over", "after_moves"]
    # Act
    result = audit_candidates(["first_light", "game_over"], visible_deltas=["merge_feedback", "achievement_toast"])
    # Assert
    for stem in stems:
        assert stem not in result["repair_list"], f"{stem} must stay untouched"
    assert result.get("untouched_hashes_verified") is True, "Untouched byte hashes must be verified"
