"""TDD red-phase tests for Phase 5 Sprint 2 Task 5 remediation gaps.

Headless only; SDL dummy drivers; fixed seeds; no window opened.
Each test asserts post-remediation state (not yet present) so all fail now.
"""

import os

os.environ["SDL_VIDEODRIVER"] = "dummy"
os.environ["SDL_AUDIODRIVER"] = "dummy"

from test_recapture_audit import audit_candidates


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


def test_untouched_bytes_identical_with_hashes():
    # Arrange
    stems = ["first_light", "game_over", "after_moves"]
    # Act
    result = audit_candidates(
        ["first_light", "game_over"], visible_deltas=["merge_feedback", "achievement_toast"]
    )
    # Assert
    for stem in stems:
        assert stem not in result["repair_list"], f"{stem} must stay untouched"
    assert result.get("untouched_hashes_verified") is True, "Untouched byte hashes must be verified"
