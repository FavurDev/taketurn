"""Gauntlet 2431d1eb R6: canonical verb registry test."""

from __future__ import annotations


def test_sequence_verbs_canonical_single_source() -> None:
    # Arrange
    import taketurn.sequence.verbs as verbs

    import taketurn.sequence.model as model
    import taketurn.sequence.dispatch as dispatch
    import taketurn.regression.generator as generator

    # Act
    mv = model.WINDOW_VERBS
    dv = dispatch._WINDOW_VERB_SCHEMAS
    gv = generator._WINDOW_VERBS
    # Assert
    assert mv is verbs.WINDOW_VERBS
    assert dv is verbs.WINDOW_VERB_SCHEMAS
    assert set(gv) <= set(verbs.WINDOW_VERBS)
    assert len(verbs.WINDOW_VERBS) == 12
    for verb in verbs.WINDOW_VERBS:
        assert verb in verbs.WINDOW_VERB_SCHEMAS, f"{verb} missing schema"
