"""The threshold strings a reader meets keep every number when their words change (WP27, D2-D4, D7).

The rewording is words only: each claim's label now says how strong it is (the science review's
"Must change" 1 to 4), and the numbers, the citation, the formula and every missing-rule reason
stay as they were. These tests pin the numbers, so a later rewording cannot drop one unseen.
"""

from __future__ import annotations

from traen.analytics.threshold_state.config import PROTOCOL_REVIEW_REFUSALS
from traen.analytics.threshold_state.consistency import _construct_suffix
from traen.analytics.threshold_state.measurement import PROTOCOL_TYPICAL_ERROR
from traen.db.models import AnchorId


def test_the_cs_and_threshold_pace_note_keeps_its_numbers_and_says_no_source_was_found():
    """D2, D3: the consistency flag's suffix for CS against threshold pace. WP42 (F79, R1 item 7): the
    unsourced 3-5 % left (E-S17); each number left names its construct and population (E-S39, E-S06),
    and no source sets the CS / threshold-pace gap itself."""
    suffix = _construct_suffix(AnchorId.CRITICAL_SPEED, AnchorId.THRESHOLD_PACE)
    for part in ("no source sets the gap between CS and threshold pace",
                 "in 10 well-trained male runners lab MLSS speed sat about 7 % below CS (Nixon 2021)",
                 "recreational marathoners raced at about 85 % of CS (Smyth 2020)",
                 "Nixon et al. 2021 (MLSS), Smyth & Muniz-Pumares 2020 (marathon); neither measures threshold pace"):
        assert part in suffix
    for unsourced in ("3-5 %", "~30 min", "coaching doctrine", "doctrine only"):
        assert unsourced not in suffix
    assert "served" not in suffix
    assert "((" not in suffix and "))" not in suffix  # the citation prints in brackets once


def test_the_cp_and_ftp_note_keeps_its_numbers_and_its_source():
    suffix = _construct_suffix(AnchorId.CRITICAL_POWER, AnchorId.FTP)
    for part in ("7 W", "-19 to +33 W", "Karsten"):
        assert part in suffix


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
