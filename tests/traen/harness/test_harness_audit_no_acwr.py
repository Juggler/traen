"""``audit-no-acwr`` catches a ratio against a baseline coming back, and passes its look-alikes.

One failing and one passing plant per offender kind, each in the scratch copy of the tree: an import
of the load model in the audit's code or entry, a ratio's name as a name or a string, a division by
or of a 28-day or previous-week figure in the session write's dose renderer, a division inside its
difference functions, and a CTL or ATL divided in a load tool. A module the check reads gone
missing fails it, so a move cannot leave the guard silently. The rule and its sources are the
check's docstring (``scripts/harness/domain_rules.py``); the incident behind it is #425, the ratio
back as ``chronic_ratio``.
"""

from __future__ import annotations

import pytest

from scripts.harness import domain_rules

AUDIT_ENTRY = "traen/coach/audit_read.py"
DOSE_RENDERER = "traen/coach/dose.py"


def _append(scratch_tree, target: str, plant: str) -> None:
    path = scratch_tree / target
    path.parent.mkdir(exist_ok=True)
    path.write_text((path.read_text(encoding="utf-8") if path.exists() else "") + plant, encoding="utf-8")


def test_the_served_audit_passes_and_a_planted_package_fails(tmp_path):
    assert domain_rules.check_audit_has_no_acwr().ok
    (tmp_path / "ramp.py").write_text("def build(planned, base):\n    return planned - base.weekly_avg_minutes_28d\n",
                                      encoding="utf-8")
    assert domain_rules.check_audit_has_no_acwr(tmp_path).ok
    (tmp_path / "ramp.py").write_text(
        "def build(planned, base):\n"
        "    chronic_ratio = planned / base.weekly_avg_minutes_28d\n"
        "    return chronic_ratio\n",
        encoding="utf-8",
    )
    result = domain_rules.check_audit_has_no_acwr(tmp_path)
    assert not result.ok and "chronic_ratio" in result.detail


@pytest.mark.parametrize("target, plant, finding", [
    # the load model, whose ATL over CTL is the ACWR, imported in any form by the audit's DB entry
    (AUDIT_ENTRY, "\nfrom traen.analytics.load import seed_state\n", "imports traen.analytics.load"),
    (AUDIT_ENTRY, "\nfrom ..analytics import load\n", "imports traen.analytics.load"),
    # a ratio's name: a def, a getattr's string, a dump's key, in a subpackage a load tool grows
    (AUDIT_ENTRY, "\nasync def chronic_ramp_of(week):\n    return None\n", "chronic_ramp_of"),
    ("traen/analytics/audit/ramp.py", "\n\ndef _x(row):\n    return getattr(row, 'wow_ratio')\n", "wow_ratio"),
    ("traen/analytics/load.py", "\n_ROW = {'chronic_ratio': None}\n", "chronic_ratio"),
    ("traen/analytics/forecast/per_sport/__init__.py", "\nacwr = None\n", "acwr"),
    # the dose renderer: planned ÷ the 28-day average (E-S35), a difference column turned back into a
    # percentage (D201, E-S193), planned ÷ the week before (E-S20)
    (DOSE_RENDERER, "\ndef _x(row):\n    return row.planned_minutes / row.baseline_weekly_minutes_28d\n",
     "divides row.planned_minutes by row.baseline_weekly_minutes_28d"),
    (DOSE_RENDERER, "\ndef _x(vs_prev_week, v):\n    vs_prev_week //= v\n    return vs_prev_week\n",
     "divides vs_prev_week by v"),
    (DOSE_RENDERER, "\ndef _x(row):\n    return row.planned_minutes / row.prev_week_done_minutes\n",
     "divides row.planned_minutes by row.prev_week_done_minutes"),
    # the ratio under a name no list holds: a CTL or an ATL divided in a load tool
    ("traen/analytics/load.py", "\n\ndef _x(point):\n    return round(point.atl / point.ctl, 2)\n",
     "divides point.atl by point.ctl"),
    ("traen/coach/forecast_read.py", "\n\ndef _x(row, form):\n    form //= row['fx_ctl']\n    return form\n",
     "divides form by row['fx_ctl']"),
])
def test_a_planted_ratio_fails(scratch_tree, target, plant, finding):
    _append(scratch_tree, target, plant)
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and f"{target}:" in result.detail and finding in result.detail, result.detail


@pytest.mark.parametrize("target, plant", [
    (AUDIT_ENTRY, "\nfrom traen.analytics import week\n"),  # another analytics module
    (DOSE_RENDERER, "\ndef _x(row):\n    return row.planned_minutes - row.baseline_weekly_minutes_28d\n"),
    (DOSE_RENDERER, "\ndef _x(row):\n    return row.total_planned_minutes / 60\n"),  # an hour of no baseline
    ("traen/analytics/load.py", "\n\ndef _x(ctl, minutes_28d):\n    return ctl - minutes_28d / 4.0\n"),
    ("traen/analytics/load.py", "\n\ndef _x(exactly, atlas):\n    return exactly / atlas\n"),  # the letters only
])
def test_its_look_alike_passes(scratch_tree, target, plant):
    _append(scratch_tree, target, plant)
    result = domain_rules.check_audit_has_no_acwr()
    assert result.ok, result.detail


def test_a_module_calling_the_assembler_off_its_module_is_held_to_the_rule(scratch_tree):
    (scratch_tree / "traen/pages/_probe_audit.py").write_text(
        "from traen.analytics.load import seed_state\nfrom traen.analytics.audit import dated\n\n"
        "CALL = dated.assemble_dated_audit\n", encoding="utf-8",
    )
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and "traen/pages/_probe_audit.py:1: imports traen.analytics.load" in result.detail


def test_a_division_in_a_difference_function_fails_and_so_does_one_gone_missing(scratch_tree):
    """A percentage under neutral names, inside the functions that compute the difference columns (D201)."""
    path = scratch_tree / DOSE_RENDERER
    text = path.read_text(encoding="utf-8")
    old = "    return _signed(round(planned) - round(other))\n"
    assert text.count(old) == 1
    path.write_text(text.replace(old, "    return _signed(round((planned - other) * 100 / other))\n"), encoding="utf-8")
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and "divides" in result.detail and "a difference function" in result.detail, result.detail
    path.write_text(text.replace("def _less(", "def _minus("), encoding="utf-8")
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and "no function _less" in result.detail, result.detail


def test_the_dose_renderer_may_say_why_the_ratio_is_absent_and_must_exist(scratch_tree):
    path = scratch_tree / DOSE_RENDERER
    differences = "".join(f"\n\ndef {name}(planned, other):\n    return planned - other\n"
                          for name in domain_rules.DOSE_DIFFERENCE_FUNCTIONS)
    path.write_text('"""Never a wow_ratio here."""\n\n\ndef spike(run):\n'
                    '    return run.longest_planned_minutes / run.longest_minutes_30d\n' + differences,
                    encoding="utf-8")
    assert domain_rules.check_audit_has_no_acwr().ok
    path.unlink()
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and "teach this check" in result.detail, result.detail


def test_a_load_tools_docstring_may_say_why_a_ratio_is_absent_and_its_module_must_exist(scratch_tree):
    path = scratch_tree / "traen/coach/forecast_read.py"
    text = path.read_text(encoding="utf-8")
    assert text.startswith('"""')
    path.write_text('"""No acwr and no ramp_pct here (E-S20). ' + text[3:], encoding="utf-8")
    assert domain_rules.check_audit_has_no_acwr().ok
    path.unlink()
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and "traen/coach/forecast_read.py is missing" in result.detail, result.detail


def test_an_audit_entry_the_check_cannot_find_fails(scratch_tree):
    """Renamed or moved without the assembler, the entry would leave the guard silently."""
    (scratch_tree / AUDIT_ENTRY).write_text("def build_dated_audit():\n    return None\n", encoding="utf-8")
    result = domain_rules.check_audit_has_no_acwr()
    assert not result.ok and "teach this check" in result.detail, result.detail
