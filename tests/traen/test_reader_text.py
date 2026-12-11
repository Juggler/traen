"""The threshold strings a reader meets keep every number when their words change (WP27, D2-D4, D7).

The rewording is words only: each claim's label now says how strong it is (the science review's
"Must change" 1 to 4), and the numbers, the citation, the formula and every missing-rule reason
stay as they were. These tests pin the numbers, so a later rewording cannot drop one unseen.
"""

from __future__ import annotations

from traen.analytics.threshold_state.config import PROTOCOL_REVIEW_REFUSALS, TALK_TEST_RULE
from traen.analytics.threshold_state.measurement import PROTOCOL_TYPICAL_ERROR
from traen.db.models import AnchorId


def test_the_ftp_ramp_refusal_keeps_its_formula_and_every_missing_rule():
    """D7: only the attribution changes."""
    refusal = PROTOCOL_REVIEW_REFUSALS["ftp_ramp"]
    for part in (
        "FTP = 0.75 × power of the last completed 1-min stage",
        # the three rules the convention does not give
        "what completes a stage (how much of its 60 s must be held, and how far below the target "
        "still counts)",
        "whether a stage's power is its target or its recorded mean",
        "how stages are delimited when the file carries no lap per stage",
        "Until a sourced rule exists, declare on judgement",
        "the ramp-test convention",
    ):
        assert part in refusal
    assert "served" not in refusal and "zones-and-testing" not in refusal


def test_the_3_min_all_out_bias_keeps_its_number_and_its_label():
    """D4."""
    about = PROTOCOL_TYPICAL_ERROR[("cp_3min_allout", AnchorId.CRITICAL_POWER)].what_it_is_about
    assert "~5-8 %" in about
    assert "no source found" in about
    assert "served" not in about


def test_the_talk_test_rule_is_the_reviewers_text():
    """WORKLOG D254: the sport-science reviewer's text (E-S243), the stage's HR its mean, as ``thresholds``
    shows it, in declare_threshold's note, which stores no HR (the post-review); both talk tests serve it as
    their refusal."""
    assert TALK_TEST_RULE == (
        "lt1_power_talk / lt1_pace_talk: equal stages, a standard passage read at the end of each; stop at "
        "the equivocal stage, the first where speech is not comfortable. Declare the last comfortable stage's "
        "power or pace as LT1; in declare_threshold's note, its stage mean HR and the equivocal stage's power "
        "or pace and mean HR. LT1 lies between the two."
    )
    assert all(TALK_TEST_RULE in PROTOCOL_REVIEW_REFUSALS[p] for p in ("lt1_power_talk", "lt1_pace_talk"))
