# tests/traen/analytics/threshold_state/test_consistency.py
from traen.analytics.threshold_state.consistency import (
    cp_vs_ftp_gap,
    sport_data_gap,
)
from traen.analytics.threshold_state.formatters import format_display
from traen.analytics.threshold_state.models import (
    AnchorId,
    AuthoritativeAnchor,
    ConsistencyFlagSeverity,
    SelectionStatus,
)


def _a(anchor_id, value):
    return AuthoritativeAnchor(
        anchor_id=anchor_id,
        selection_status=SelectionStatus.AUTHORITATIVE,
        value=value,
        selection_reason="x",
    )


# Gap 6 (2026-08-02 review): a DOCUMENTED method difference is information, not a
# consistency failure. Karsten et al. put CP ~7 W above FTP with limits of agreement
# of -19 to +33 W, so at 250 W a 5-6 % gap sits inside the published behaviour and
# reporting it as moderate/major told the coach a normal finding was a problem. The
# flag still fires at the same distances; only its severity changed.
def test_cp_vs_ftp_moderate_gap():
    flag = cp_vs_ftp_gap([_a(AnchorId.FTP, 250), _a(AnchorId.CRITICAL_POWER, 263)])
    assert flag is not None
    assert flag.severity == ConsistencyFlagSeverity.INFO


def test_cp_vs_ftp_no_gap_returns_none():
    flag = cp_vs_ftp_gap([_a(AnchorId.FTP, 260), _a(AnchorId.CRITICAL_POWER, 262)])
    assert flag is None


def test_cp_vs_ftp_major_gap():
    flag = cp_vs_ftp_gap([_a(AnchorId.FTP, 250), _a(AnchorId.CRITICAL_POWER, 280)])
    assert flag.severity == ConsistencyFlagSeverity.INFO


def test_the_hrmax_check_that_never_ran_is_gone():
    """It was always passed an empty input (WP47; the first science pre-review, section 7): a reading above the
    stored HRmax belongs to the detector's question, never to a threshold flag."""
    import inspect

    from traen.analytics.threshold_state import consistency

    assert not hasattr(consistency, "hrmax_implausible")
    assert "observed_max_hr_by_sport" not in inspect.signature(consistency.run_all).parameters


def test_sport_data_gap():
    flag = sport_data_gap([], sport_label="cycling")
    assert flag.severity == ConsistencyFlagSeverity.MAJOR


def test_power_anchor_display_is_integer():
    disp, unit = format_display(AnchorId.FTP, 307.69565217391306, "W")
    assert disp == "308" and unit == "W"


def test_hr_anchor_display_is_integer():
    disp, _ = format_display(AnchorId.LTHR_CYCLING, 162.4, "bpm")
    assert disp == "162"
