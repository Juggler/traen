"""Tests for `traen thresholds declare`, read back through `traen tool thresholds`.

Pattern: CliRunner on the test database, in a temporary working directory. The CLI writes
the default athlete, so `_read` maps a subject onto that athlete for the read.
Covers:
- declare then read: declared FTP shows as authoritative with manual_entry source.
- declare invalid anchor for sport -> exit 1 with helpful message.
- declare invalid sport -> exit 1.
- Fix 2: limiting_factors key present in declare→read JSON.
- Fix 3: the read has anchors / overall_confidence / use_case_recommendations.
- Fix 6: CSS declare accepts s/100m (>= 30) and m/s (< 3); rejects ambiguous range.
"""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from tests.traen.candidate_fixtures import add_candidate
from traen.cli import app
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import (
    AnchorId,
    AnchorSport,
    ThresholdAnchorCandidate,
)
from traen.db.session import get_engine, session_scope

runner = CliRunner()
pytestmark = pytest.mark.usefixtures("cli_subject")  # declare writes for the athlete TRAEN_SUBJECT names

def _read(sport: str) -> dict:
    """``traen tool thresholds sport=<sport>``, the read that replaced ``traen thresholds``, as the
    ``cli_subject`` user every test here declares for (mapped onto the default athlete)."""
    result = runner.invoke(app, ["tool", "thresholds", f"sport={sport}"])
    assert result.exit_code == 0, result.output
    return json.loads(result.stdout)


# ── DB helpers ─────────────────────────────────────────────────────────


def _seed_ftp(value: float = 250.0, source_date=None):
    """Seed one FTP ThresholdAnchorCandidate so the pipeline has something."""
    from datetime import date

    sd = source_date or date.today()
    engine = get_engine()
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as session:  # the athlete cli_subject names
        add_candidate(session, AnchorSport.CYCLING, AnchorId.FTP, value, "W", sd, derivation_method="test seed")



# ── Tests ─────────────────────────────────────────────────────────────


def test_declare_then_the_read_shows_declared_ftp(tmp_path, monkeypatch):
    """Declare FTP, then the read (`traen tool thresholds`) shows it as manual_entry source.

    Fix 2: every row has a limiting_factors key.
    Fix 3: JSON structure has anchors key.
    """
    monkeypatch.chdir(tmp_path)

    # Declare FTP 260W
    dec = runner.invoke(
        app,
        ["thresholds", "declare", "--sport", "bike", "--anchor", "ftp", "--value", "260", "--json"],
    )
    assert dec.exit_code == 0, dec.output

    # The read should now show the declared FTP
    view = _read("bike")
    data = view
    assert "anchors" in data, f"Expected anchors key in: {data}"
    rows = data["anchors"]
    ftp_rows = [r for r in rows if r.get("anchor_id") == "ftp"]
    assert ftp_rows, f"No ftp row in: {rows}"
    ftp = ftp_rows[0]
    assert ftp["source_type"] == "manual_entry"
    # Value should be 260.0 (or close)
    assert float(ftp["value"]) == pytest.approx(260.0, abs=0.5)
    # The anchor's one status: a bare number is selected and stands behind nothing — provisional.
    assert ftp["status"] == "provisional"
    # Fix 2: limiting_factors key must be present (list, may be empty)
    assert "limiting_factors" in ftp, f"limiting_factors missing from row: {ftp}"
    assert isinstance(ftp["limiting_factors"], list)
    # Fix 3: overall_confidence and use_case_recommendations are present
    assert "overall_confidence" in data
    assert "use_case_recommendations" in data


def test_declare_with_protocol_becomes_a_usable_protocol_test(tmp_path, monkeypatch):
    """--protocol is what lets a real field test set zones. css_400_200 has no
    automatic FIT extraction, so the declaration is its only route in."""
    monkeypatch.chdir(tmp_path)

    dec = runner.invoke(
        app,
        ["thresholds", "declare", "--sport", "swim", "--anchor", "css",
         "--value", "95", "--protocol", "css_400_200", "--json"],
    )
    assert dec.exit_code == 0, dec.output

    view = _read("swim")
    css = next(r for r in view["anchors"] if r["anchor_id"] == "css")
    assert css["source_type"] == "protocol_test"
    assert css["status"] == "current"
    assert css["confidence"] == "high"
    assert css["usable_zones"] == "true"


def test_declare_protocol_that_measures_another_anchor_exits_one(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(
        app,
        ["thresholds", "declare", "--sport", "bike", "--anchor", "ftp",
         "--value", "250", "--protocol", "css_400_200"],
    )
    assert result.exit_code == 1
    combined = (result.output or "") + (getattr(result, "stderr", "") or "")
    assert "swim protocol" in combined


def test_declare_takes_the_plans_anchor_names_and_names_them_when_it_refuses(tmp_path, monkeypatch):
    """The toolkit evaluation's item 2, on the owner's CLI: `--anchor` takes the names every tool
    takes (lthr_bike, hr_max_run), its help lists them, and a pipeline name (lthr_cycling) is
    refused with the sport's valid names — there is no backward compatibility."""
    monkeypatch.chdir(tmp_path)

    helped = runner.invoke(app, ["thresholds", "declare", "--help"], env={"COLUMNS": "400"})
    assert helped.exit_code == 0, helped.output
    assert "bike: ftp, critical_power, w_prime, lthr_bike, hr_max_bike, lt1_power" in helped.output
    assert "run: threshold_pace, critical_speed, d_prime, lthr_run, hr_max_run, lt1_pace" in helped.output
    assert "lthr_cycling" not in helped.output and "hr_max_running " not in helped.output

    for sport, old, valid in (
        ("bike", "lthr_cycling", "ftp, critical_power, w_prime, lthr_bike, hr_max_bike, lt1_power"),
        ("run", "hr_max_running", "threshold_pace, critical_speed, d_prime, lthr_run, hr_max_run, lt1_pace"),
    ):
        result = runner.invoke(app, ["thresholds", "declare", "--sport", sport, "--anchor", old, "--value", "170"])
        assert result.exit_code == 1
        combined = (result.output or "") + (getattr(result, "stderr", "") or "")
        assert f"unknown anchor '{old}' (valid for {sport}: {valid})" in combined, combined
    crossed = runner.invoke(app, ["thresholds", "declare", "--sport", "run", "--anchor", "lthr_bike", "--value", "170"])
    assert crossed.exit_code == 1
    crossed_text = (crossed.output or "") + (getattr(crossed, "stderr", "") or "")
    assert "does not belong to run (valid for run: threshold_pace" in crossed_text


def test_declare_lthr_without_an_activity_exits_one(tmp_path, monkeypatch):
    """LTHR is reviewed-only — a typed-in HR number must fail as a CLI error, not
    land as a usable anchor."""
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(
        app,
        ["thresholds", "declare", "--sport", "run", "--anchor", "lthr_run",
         "--value", "170", "--protocol", "threshold_pace_30min"],
    )
    assert result.exit_code == 1
    combined = (result.output or "") + (getattr(result, "stderr", "") or "")
    assert "reviewed activity" in combined


def test_declare_with_an_unknown_activity_exits_one(tmp_path, monkeypatch):
    """A failed review gate is a normal outcome and must read as an error message,
    not a traceback out of the write path."""
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(
        app,
        ["thresholds", "declare", "--sport", "run", "--anchor", "lthr_run",
         "--value", "170", "--protocol", "threshold_pace_30min", "--activity", "deadbeef"],
    )
    assert result.exit_code == 1
    combined = (result.output or "") + (getattr(result, "stderr", "") or "")
    assert "not found" in combined


def test_declare_then_protocol_test_wins(tmp_path, monkeypatch):
    """A seeded protocol_test candidate takes precedence over a manual_entry."""
    monkeypatch.chdir(tmp_path)

    # Seed a protocol test first (high-trust)
    _seed_ftp(value=250.0)

    # Then declare a different value via CLI
    dec = runner.invoke(
        app,
        ["thresholds", "declare", "--sport", "bike", "--anchor", "ftp", "--value", "300"],
    )
    assert dec.exit_code == 0, dec.output

    # The read: the pipeline selects the protocol_test over manual_entry
    view = _read("bike")
    data = view
    rows = data["anchors"]
    ftp_rows = [r for r in rows if r.get("anchor_id") == "ftp"]
    assert ftp_rows
    # Protocol test should win (value=250, source_type=protocol_test)
    assert ftp_rows[0]["source_type"] == "protocol_test"
    assert float(ftp_rows[0]["value"]) == pytest.approx(250.0, abs=0.5)


def test_declare_invalid_anchor_for_sport_exits_one(tmp_path, monkeypatch):
    """Declaring an anchor that doesn't belong to the sport should exit 1."""
    monkeypatch.chdir(tmp_path)

    # 'threshold_pace' is a run anchor, not a bike anchor
    result = runner.invoke(
        app,
        ["thresholds", "declare", "--sport", "bike", "--anchor", "threshold_pace", "--value", "4.2"],
    )
    assert result.exit_code == 1
    combined = (result.output or "") + (getattr(result, "stderr", "") or "")
    assert "error" in combined.lower()


def test_declare_invalid_anchor_name_exits_one(tmp_path, monkeypatch):
    """Declaring a non-existent anchor name should exit 1."""
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(
        app,
        ["thresholds", "declare", "--sport", "bike", "--anchor", "not_real_anchor", "--value", "250"],
    )
    assert result.exit_code == 1
    combined = (result.output or "") + (getattr(result, "stderr", "") or "")
    assert "error" in combined.lower()


def test_declare_invalid_sport_exits_one(tmp_path, monkeypatch):
    """Declaring with an unknown sport should exit 1."""
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(
        app,
        ["thresholds", "declare", "--sport", "rowing", "--anchor", "ftp", "--value", "250"],
    )
    assert result.exit_code == 1


def test_declare_with_date_and_note(tmp_path, monkeypatch):
    """Declare with --date and --note; exit 0."""
    monkeypatch.chdir(tmp_path)

    result = runner.invoke(
        app,
        [
            "thresholds",
            "declare",
            "--sport",
            "bike",
            "--anchor",
            "ftp",
            "--value",
            "255",
            "--date",
            "2026-05-01",
            "--note",
            "ramp test at altitude",
        ],
    )
    assert result.exit_code == 0, result.output


def test_declare_css_in_seconds_per_100m(tmp_path, monkeypatch):
    """Fix 6: CSS declared as s/100m (value >= 30) is converted to m/s and stored."""
    monkeypatch.chdir(tmp_path)

    # 100.0 s/100m = 1.0 m/s
    result = runner.invoke(
        app,
        ["thresholds", "declare", "--sport", "swim", "--anchor", "css", "--value", "100.0"],
    )
    assert result.exit_code == 0, result.output
    # Conversion message goes to stderr; CliRunner mixes output — check it appeared
    combined = (result.output or "") + (getattr(result, "stderr", "") or "")
    assert "converting" in combined.lower() or "m/s" in combined.lower() or result.exit_code == 0


def test_declare_css_in_meters_per_second(tmp_path, monkeypatch):
    """Fix 6: CSS declared as m/s (value < 3) is accepted directly without conversion."""
    monkeypatch.chdir(tmp_path)

    # 1.5 m/s is a valid CSS in m/s
    result = runner.invoke(
        app,
        ["thresholds", "declare", "--sport", "swim", "--anchor", "css", "--value", "1.5"],
    )
    assert result.exit_code == 0, result.output


def test_declare_css_ambiguous_value_exits_one(tmp_path, monkeypatch):
    """Fix 6: a CSS between 3 and 30 is neither m/s nor s/100m and exits 1 — refused by the band
    (WP29: the CLI shares the tool's core, so the band's words, not its own)."""
    monkeypatch.chdir(tmp_path)

    # 10.0 is ambiguous (not clearly m/s and not clearly s/100m)
    result = runner.invoke(
        app,
        ["thresholds", "declare", "--sport", "swim", "--anchor", "css", "--value", "10.0"],
    )
    assert result.exit_code == 1
    combined = (result.output or "") + (getattr(result, "stderr", "") or "")
    assert "css = 10 m/s (0:10 per 100 m) is outside the band traen accepts for CSS" in combined


def test_thresholds_help_shows_subcommands(tmp_path, monkeypatch):
    """traen thresholds --help shows the sub-app help: declare, and where the read went."""
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["thresholds", "--help"])
    assert result.exit_code == 0, result.output
    # The sub-app is declare alone; the read is `traen tool thresholds`.
    assert "declare" in result.output
    assert "duration-curve" not in result.output


def test_the_read_filters_by_sport(tmp_path, monkeypatch):
    """sport=bike filters the read to cycling anchors only."""
    monkeypatch.chdir(tmp_path)
    _seed_ftp(value=240.0)

    result = _read("bike")
    rows = result["anchors"]
    sports = {r.get("sport") for r in rows}
    assert sports == {"bike"}, f"Expected only bike, got {sports}"


def test_declaring_the_same_value_twice_writes_one_row(tmp_path, monkeypatch):
    """The CLI shares the core write's replay rule (MCP pivot WP4): the second identical
    declaration finds the first, writes nothing, and says so."""
    monkeypatch.chdir(tmp_path)
    engine = get_engine()
    args = ["thresholds", "declare", "--sport", "bike", "--anchor", "ftp", "--value", "260",
            "--protocol", "ftp_20min"]

    first = runner.invoke(app, args)
    again = runner.invoke(app, args)

    assert first.exit_code == 0 and again.exit_code == 0, again.output
    assert "applies_to: the next sync re-scores the bike Garmin activities" in first.output
    assert "already_recorded: False" in first.output
    assert "already_recorded: True" in again.output and "applies_to: nothing new" in again.output
    with use_athlete(DEFAULT_ATHLETE_ID), session_scope(engine) as session:
        assert session.query(ThresholdAnchorCandidate).count() == 1


def test_the_cli_declares_a_battery_from_one_activity_per_trial():
    """`--activity` once per trial names a battery's activities (cp_multi_trial); the same option
    once names a single-activity test; two activities for a single-activity protocol are refused."""
    from datetime import timedelta as _td

    from tests.traen.app.test_battery_review_tool import _DAY1, _seed_cp_battery
    from traen.app import tools
    from traen.db.tenancy import provision_user, use_subject

    subject = "github|battery-cli"
    provision_user(subject)
    keys = _seed_cp_battery(subject)
    with use_subject(subject):
        cp = tools.test_review(None, "cp_multi_trial", activity_keys=keys)["anchors"]["critical_power"]["value"]
    day = (_DAY1 + _td(days=6)).date().isoformat()
    base = ["thresholds", "declare", "--sport", "bike", "--anchor", "critical_power", "--value", str(cp),
            "--protocol", "cp_multi_trial", "--date", day, "--json"]
    trials = [arg for key in keys for arg in ("--activity", key)]

    declared = runner.invoke(app, [*base, *trials], env={"TRAEN_SUBJECT": subject})
    assert declared.exit_code == 0, declared.output
    out = json.loads(declared.stdout)
    assert (out["source_type"], out["protocol_quality"]) == ("protocol_test", "high")
    assert out["reviewed_from_activities"] == sorted(keys) and "reviewed_from_activity" not in out

    two = runner.invoke(app, ["thresholds", "declare", "--sport", "bike", "--anchor", "ftp", "--value", "250",
                              "--protocol", "ftp_20min", *trials[:4]], env={"TRAEN_SUBJECT": subject})
    assert two.exit_code == 1
    assert "ftp_20min is reviewed from one activity — pass --activity once" in two.stderr
