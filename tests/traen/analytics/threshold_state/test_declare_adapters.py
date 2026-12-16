"""One declaration, two adapters: the `declare_threshold` tool and `traen thresholds declare` (WP29 step 3).

Both shape one core (`declare.declare_threshold_value`), so a value is accepted, converted or
refused alike and the CLI prints exactly what the tool returns. The pins are the science
pre-review's ("Tests the merge must pin", decision 5): the CSS and run-pace spellings, the
`lt1_pace_swim` conversion, every `PLAUSIBLE_BAND` edge accepted at the edge and refused just
outside, and a backdated declaration that lands stale and is not selected.
"""

from __future__ import annotations

import datetime as dt
import itertools
import json

import pytest
from typer.testing import CliRunner

from traen.analytics.threshold_state.bands import PLAUSIBLE_BAND
from traen.analytics.threshold_state.vocabulary import anchor_name
from traen.app import tools
from traen.app.surface import use_tool_caller
from traen.cli import app
from traen.db.context import use_athlete
from traen.db.models import AnchorId
from traen.db.tenancy import provision_user, use_subject
from traen.timezone import athlete_today

runner = CliRunner()
_SEQ = itertools.count()
ADAPTERS = ("tool", "cli")

#: The sport word each anchor is declared under.
SPORT_OF = {
    AnchorId.FTP: "bike", AnchorId.CRITICAL_POWER: "bike", AnchorId.W_PRIME: "bike", AnchorId.LT1_POWER: "bike",
    AnchorId.LTHR_CYCLING: "bike", AnchorId.HR_MAX_CYCLING: "bike",
    AnchorId.THRESHOLD_PACE: "run", AnchorId.CRITICAL_SPEED: "run", AnchorId.D_PRIME: "run",
    AnchorId.LT1_PACE: "run", AnchorId.LTHR_RUNNING: "run", AnchorId.HR_MAX_RUNNING: "run",
    AnchorId.CSS: "swim", AnchorId.LT1_PACE_SWIM: "swim",
}


def _fresh() -> str:
    subject = f"test|declare-{next(_SEQ)}"
    provision_user(subject)
    return subject


def declare(adapter: str, subject: str, sport: str, anchor: str, value, **options) -> dict | str:
    """The declaration through one adapter: its result as a dict, or its refusal's text."""
    if adapter == "tool":
        with use_subject(subject), use_tool_caller("mcp"):
            try:
                return tools.declare_threshold(sport, anchor, value, **options)
            except ValueError as exc:
                return str(exc)
    args = ["thresholds", "declare", "--sport", sport, "--anchor", anchor, "--value", str(value), "--json"]
    if options.get("protocol"):
        args += ["--protocol", options["protocol"]]
    if options.get("declared_date"):
        args += ["--date", str(options["declared_date"])]
    result = runner.invoke(app, args, env={"TRAEN_SUBJECT": subject})
    if result.exit_code == 0:
        return json.loads(result.stdout)
    error = result.stderr.strip()
    return error.removeprefix("error: ")


@pytest.fixture(params=ADAPTERS)
def adapter(request) -> str:
    return request.param


@pytest.mark.parametrize("value", ["1:35/100m", 95, 1.0526], ids=["pace-text", "s-per-100m", "m-per-s"])
def test_three_spellings_of_one_css_store_one_value(adapter, value):
    out = declare(adapter, _fresh(), "swim", "css", value)
    assert isinstance(out, dict), out
    assert out["value"] == pytest.approx(100 / 95, abs=1e-4)
    assert out["display"] == "1:35 min/100m"


def test_a_css_of_29_9_is_refused(adapter):
    out = declare(adapter, _fresh(), "swim", "css", 29.9)
    assert isinstance(out, str) and "outside the band traen accepts for CSS" in out


def test_an_lt1_swim_pace_in_seconds_per_100m_converts(adapter):
    out = declare(adapter, _fresh(), "swim", "lt1_pace_swim", 105)
    assert isinstance(out, dict), out
    assert out["value"] == pytest.approx(100 / 105, abs=1e-4)
    assert out["conversion"] == "converted 105 s/100m -> 0.952 m/s"


def test_a_run_pace_as_text_converts(adapter):
    out = declare(adapter, _fresh(), "run", "threshold_pace", "4:15/km")
    assert isinstance(out, dict), out
    assert out["value"] == pytest.approx(1000 / 255, abs=1e-4)
    assert out["display"] == "4:15 min/km"


def test_a_run_pace_typed_in_seconds_is_refused_with_the_pace_hint(adapter):
    out = declare(adapter, _fresh(), "run", "threshold_pace", 255)
    assert isinstance(out, str) and "'4:15/km'" in out and "outside the plausible" in out


#: One anchor per unit a band is read in: watts, kJ, bpm, a run's m/s, metres and a swim's m/s.
_ONE_PER_UNIT = (AnchorId.FTP, AnchorId.W_PRIME, AnchorId.LTHR_RUNNING, AnchorId.THRESHOLD_PACE, AnchorId.D_PRIME,
                 AnchorId.CSS)


def _edges():
    for anchor_id in _ONE_PER_UNIT:
        lo, hi = PLAUSIBLE_BAND[anchor_id]
        yield pytest.param(anchor_id, lo, True, id=f"{anchor_name(anchor_id)}-floor")
        yield pytest.param(anchor_id, lo * (1 - 1e-4), False, id=f"{anchor_name(anchor_id)}-under")
        yield pytest.param(anchor_id, hi, True, id=f"{anchor_name(anchor_id)}-ceiling")
        yield pytest.param(anchor_id, hi * (1 + 1e-4), False, id=f"{anchor_name(anchor_id)}-over")


@pytest.mark.parametrize("anchor_id, value, accepted", list(_edges()))
def test_a_band_edge_is_accepted_and_just_outside_refused(anchor_id, value, accepted):
    """Through the tool alone: the band is the core's, and the two tests below pin the CLI to print what
    the tool returns, for an acceptance and for a refusal."""
    out = declare("tool", _fresh(), SPORT_OF[anchor_id], anchor_name(anchor_id), value)
    if accepted:
        assert isinstance(out, dict), out
        assert out["value"] == pytest.approx(value)
    else:
        assert isinstance(out, str), out
        assert "outside the" in out


@pytest.mark.parametrize("days_back, band", [(130, "stale"), (200, "very_stale")])
def test_a_declaration_dated_past_its_aging_band_is_stale_and_not_selected(adapter, days_back, band):
    """FTP ages 42 / 98 / 168 days (`config.STALENESS_BANDS`): past 98 it is stale, past 168 very
    stale; either way its one status is "stale" (`status.STALE_BANDS`) and it is not selected."""
    subject = _fresh()
    with use_subject(subject):
        from traen.db.tenancy import resolve_athlete_id

        with use_athlete(resolve_athlete_id(subject)):
            day = athlete_today() - dt.timedelta(days=days_back)
    out = declare(adapter, subject, "bike", "ftp", 255, protocol="ftp_20min", declared_date=day.isoformat())
    assert isinstance(out, dict), out
    assert out["selected"] is False
    assert (out["selection"]["status"], out["selection"]["staleness"], out["selection"]["value"]) == (
        "stale", band, 255.0)


@pytest.mark.parametrize("sport, anchor, value, options", [
    ("bike", "ftp", 260, {}),
    ("bike", "ftp", 268, {"protocol": "ftp_20min"}),
    ("swim", "css", "1:35/100m", {"protocol": "css_400_200"}),
    ("run", "threshold_pace", "4:15/km", {}),
    ("run", "lthr_run", 171, {}),
])
def test_the_cli_prints_what_the_tool_returns(sport, anchor, value, options):
    tool = declare("tool", _fresh(), sport, anchor, value, **options)
    cli = declare("cli", _fresh(), sport, anchor, value, **options)
    assert isinstance(tool, dict), tool
    assert cli == tool


@pytest.mark.parametrize("sport, anchor, value, options", [
    ("bike", "threshold_pace", 4.2, {}),
    ("bike", "ftp", 250, {"protocol": "threshold_pace_30min"}),
    ("bike", "not_an_anchor", 250, {}),
    ("run", "lthr_run", 171, {"protocol": "threshold_pace_30min"}),
    ("swim", "css", 10, {}),
])
def test_both_adapters_refuse_in_the_same_words(sport, anchor, value, options):
    tool = declare("tool", _fresh(), sport, anchor, value, **options)
    cli = declare("cli", _fresh(), sport, anchor, value, **options)
    assert isinstance(tool, str), tool
    assert cli == tool


def _declared_via(subject: str) -> list[str]:
    from sqlalchemy import select

    from traen.db.models import ThresholdAnchorCandidate
    from traen.db.session import open_session
    from traen.db.tenancy import resolve_athlete_id

    with use_athlete(resolve_athlete_id(subject)), open_session() as s:
        return [ref["declared_via"] for ref in s.execute(
            select(ThresholdAnchorCandidate.evidence_ref).order_by(ThresholdAnchorCandidate.created_at)
        ).scalars()]


@pytest.mark.parametrize(("first", "second"), [("tool", "cli"), ("cli", "tool")])
def test_each_adapter_stamps_its_own_channel_and_a_repeat_across_them_is_already_recorded(first, second):
    """`declared_via` names the adapter that wrote the declaration (WP42, O6): the tool its caller
    (`mcp`), the command `cli`. The same statement sent again through the other adapter is still the
    one on file: the replay identity asks that a row was declared, not by which channel."""
    subject = _fresh()
    stamp = {"tool": "mcp", "cli": "cli"}
    out = declare(first, subject, "bike", "ftp", 262, protocol="ftp_20min")
    assert isinstance(out, dict) and out["already_recorded"] is False, out
    assert _declared_via(subject) == [stamp[first]]
    again = declare(second, subject, "bike", "ftp", 262, protocol="ftp_20min")
    assert isinstance(again, dict) and again["already_recorded"] is True, again
    assert _declared_via(subject) == [stamp[first]]
