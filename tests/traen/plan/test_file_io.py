"""traen/plan/file_io.py — YAML text/files → models (the interchange boundary).

These are the old file-loader tests, retargeted: YAML stays the authoring and
import format, so its error ergonomics (line/col info, field paths, no
tracebacks) still matter — they are the agent's edit-fix feedback loop.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from tests.traen.plan_import import load_plan_yaml, load_week_yamls
from tests.traen.plan_rows import parse_macro_text, parse_week_text
from traen.plan.file_io import PlanLoadError, PlanYamlLoader, yaml_load_text

FIXTURES = Path(__file__).parent / "fixtures"


def test_load_plan_yaml_valid(tmp_path):
    plan_root = tmp_path / "plan"
    plan_root.mkdir()
    shutil.copy(FIXTURES / "valid_plan.yaml", plan_root / "plan.yaml")

    raw = load_plan_yaml(plan_root)  # the old season row's raw mapping (no model since package 5)
    assert raw["goal_races"][0]["name"] == "Sprint Triathlon"
    assert raw["blocks"][0]["name"] == "Base"
    assert raw["weekly_availability"]["mon"] == 1.0


def test_load_plan_yaml_missing_returns_none(tmp_path):
    plan_root = tmp_path / "plan"
    plan_root.mkdir()
    assert load_plan_yaml(plan_root) is None


def test_load_plan_yaml_refuses_a_key_that_is_no_column(tmp_path):
    plan_root = tmp_path / "plan"
    plan_root.mkdir()
    (plan_root / "plan.yaml").write_text(yaml.dump({"goal_racez": []}), encoding="utf-8")

    with pytest.raises(PlanLoadError) as exc_info:
        load_plan_yaml(plan_root)
    msg = str(exc_info.value)
    assert "plan.yaml" in msg and "goal_racez is no column of the season row" in msg


def test_parse_week_text_yaml_syntax_error_has_line_info():
    bad = (FIXTURES / "bad_syntax.yaml").read_text(encoding="utf-8")
    with pytest.raises(PlanLoadError) as exc_info:
        parse_week_text(bad, source="weeks/2026-W25.yaml")
    msg = str(exc_info.value)
    assert "plan load error" in msg
    assert "2026-W25.yaml" in msg
    assert "line" in msg


def test_parse_week_text_pydantic_error_no_traceback():
    with pytest.raises(PlanLoadError) as exc_info:
        parse_week_text("iso_week: not-a-week\n", source="weeks/2026-W25.yaml")
    msg = str(exc_info.value)
    assert "plan load error [" in msg
    assert "iso_week" in msg
    assert "Traceback" not in msg


def test_load_week_yamls_sorted_and_skips_non_week_files(tmp_path):
    plan_root = tmp_path / "plan"
    weeks_dir = plan_root / "weeks"
    weeks_dir.mkdir(parents=True)
    (weeks_dir / "README.yaml").write_text("notes: ignore me", encoding="utf-8")
    shutil.copy(FIXTURES / "valid_week.yaml", weeks_dir / "2026-W25.yaml")
    (weeks_dir / "2026-W26.yaml").write_text(yaml.dump({"iso_week": "2026-W26", "sessions": []}), encoding="utf-8")

    results = load_week_yamls(plan_root)
    assert [w.iso_week for w in results] == ["2026-W25", "2026-W26"]


def test_load_week_yamls_missing_dir_returns_empty(tmp_path):
    plan_root = tmp_path / "plan"
    plan_root.mkdir()
    assert load_week_yamls(plan_root) == []


def test_load_week_yamls_bad_file_raises(tmp_path):
    plan_root = tmp_path / "plan"
    weeks_dir = plan_root / "weeks"
    weeks_dir.mkdir(parents=True)
    (weeks_dir / "2026-W25.yaml").write_text(yaml.dump({"iso_week": "not-a-week"}), encoding="utf-8")
    with pytest.raises(PlanLoadError):
        load_week_yamls(plan_root)


# ── Duplicate mapping keys (issue #224) ────────────────────────────────────────
#
# `yaml.safe_load` builds a plain dict, so a repeated key keeps the LAST value
# and drops the earlier one before any schema runs. Pydantic cannot recover a
# value PyYAML already discarded, so the refusal has to happen here.

#: The issue's third probe: a nested duplicate deep inside a session's targets,
#: on an otherwise valid week. `percent: 150` was silently replaced by 90.
_DUP_INTENSITY_WEEK = (
    "iso_week: 2026-W37\n"
    "sessions:\n"
    "  - id: s_dupe000001\n"
    "    day: mon\n"
    "    sport: bike\n"
    "    title: dupe-probe\n"
    "    purpose: test\n"
    "    prescription:\n"
    "      description: dupe-probe\n"
    "      general_info:\n"
    "        title: dupe-probe\n"
    "        workout_type: endurance\n"
    "        estimated_duration_minutes: 60\n"
    "        purpose: test\n"
    "        difficulty: 5\n"
    "      session_structure:\n"
    "        - type: segment\n"
    "          intent: work\n"
    "          name: main\n"
    "          prescription: {mode: time, time_minutes: 60}\n"
    "          targets:\n"
    "            intensity:\n"
    "              percent: 150\n"
    "              percent: 90\n"
    "              of: ftp\n"
)


class TestDuplicateMappingKeys:
    """The plan YAML boundary refuses a mapping that repeats a key."""

    def test_issue_repro_root_duplicate_iso_week_is_refused(self):
        """The issue's reproduction: this returned a W38 week with no refusal."""
        with pytest.raises(PlanLoadError) as exc_info:
            parse_week_text(
                "iso_week: 2026-W37\niso_week: 2026-W38\nsessions: []\n",
                source="weeks/2026-W37.yaml",
            )
        msg = str(exc_info.value)
        assert "plan load error [weeks/2026-W37.yaml line 2, col 1]" in msg
        assert "duplicate key 'iso_week'" in msg
        assert "first defined at line 1, column 1" in msg
        assert "2026-W38" not in msg  # neither value is picked, so neither is quoted

    def test_issue_repro_nested_duplicate_is_refused(self):
        """The issue's second probe: `{'dose': {'sets': 1}}`, first value lost."""
        with pytest.raises(PlanLoadError) as exc_info:
            yaml_load_text("dose:\n  sets: 4\n  sets: 1\n", source="synthetic.yaml")
        msg = str(exc_info.value)
        assert "synthetic.yaml line 3, col 3" in msg
        assert "duplicate key 'sets'" in msg
        assert "first defined at line 2, column 3" in msg

    def test_issue_repro_duplicate_inside_a_session_list_is_refused(self):
        """The issue's third probe: nested inside a list item, `percent == 90.0`."""
        with pytest.raises(PlanLoadError) as exc_info:
            parse_week_text(_DUP_INTENSITY_WEEK, source="draft.yaml")
        msg = str(exc_info.value)
        assert "duplicate key 'percent'" in msg
        assert "draft.yaml line 24, col 15" in msg

    def test_duplicate_on_a_session_mapping_itself_is_refused(self):
        """The list item's OWN mapping, not just a nested one under it."""
        text = (
            "iso_week: 2026-W37\n"
            "sessions:\n"
            "  - id: s_aaaaaaaaaa\n"
            "    day: mon\n"
            "    day: tue\n"
        )
        with pytest.raises(PlanLoadError, match="duplicate key 'day'"):
            parse_week_text(text, source="draft.yaml")

    def test_duplicate_inside_a_block_list_is_refused_before_validation(self):
        """A macro block list, in flow style: the parse refuses before anything reads the
        collapsed dict, which is the only place the lost value was still visible."""
        with pytest.raises(PlanLoadError) as exc_info:
            parse_macro_text("blocks: [{name: Base, name: Build}]\n", source="plan.yaml")
        msg = str(exc_info.value)
        assert "duplicate key 'name'" in msg
        assert "plan.yaml line 1, col" in msg  # flow style: one line, two columns

    def test_parse_macro_text_refuses_a_duplicate_too(self):
        """The macro boundary, not only the week one."""
        with pytest.raises(PlanLoadError, match="duplicate key 'notes'"):
            parse_macro_text("notes: first\nnotes: second\n", source="plan.yaml")

    @pytest.mark.parametrize(
        "label,text,shown",
        [
            ("double-quoted vs bare", 'a: 1\n"a": 2\n', "'a'"),
            ("single-quoted vs bare", "a: 1\n'a': 2\n", "'a'"),
            ("bool spellings", "true: 1\nTrue: 2\n", "True"),
            ("bool vs the int it equals", "true: 1\n1: 2\n", "1"),
            ("null spellings", "null: 1\n~: 2\n", "None"),
            ("int spellings", "1: a\n0x1: b\n", "1"),
            ("float spellings", "1.0: a\n1.00: b\n", "1.0"),
        ],
    )
    def test_different_spellings_of_one_key_are_one_key(self, label, text, shown):
        """Comparison is on the CONSTRUCTED key — what the dict would collapse.

        Every pair here is two source spellings PyYAML resolves to the same
        scalar, so the dict it builds holds one entry and one of the two values
        is gone. Quoting a key does not make it a different key.
        """
        with pytest.raises(PlanLoadError) as exc_info:
            yaml_load_text(text, source="spellings.yaml")
        assert f"duplicate key {shown}" in str(exc_info.value), label

    def test_repeating_a_field_in_separate_mappings_stays_valid(self):
        """Two sessions may both be on Monday — uniqueness is per mapping."""
        loaded = yaml_load_text(
            "sessions:\n  - {day: mon, title: A}\n  - {day: mon, title: B}\nnotes: {day: mon}\n",
            source="week.yaml",
        )
        assert loaded == {
            "sessions": [{"day": "mon", "title": "A"}, {"day": "mon", "title": "B"}],
            "notes": {"day": "mon"},
        }

    def test_valid_interchange_fixtures_still_parse(self):
        """The refusal must not cost the boundary its ordinary job."""
        week = parse_week_text(
            (FIXTURES / "valid_week.yaml").read_text(encoding="utf-8"), source="valid_week.yaml"
        )
        assert week.iso_week == "2026-W25"
        assert week.sessions[0].sport == "bike"
        plan = parse_macro_text(
            (FIXTURES / "valid_plan.yaml").read_text(encoding="utf-8"), source="valid_plan.yaml"
        )
        assert plan["goal_races"][0]["name"] == "Sprint Triathlon"

    def test_unhashable_key_keeps_its_own_diagnostic(self):
        """A complex key is not a duplicate question — PyYAML still reports it."""
        with pytest.raises(PlanLoadError) as exc_info:
            yaml_load_text("? [1, 2]\n: v\n", source="complex.yaml")
        assert "found unhashable key" in str(exc_info.value)

    def test_safe_loader_protections_survive(self):
        """Still a SafeLoader: an arbitrary Python tag has no constructor."""
        with pytest.raises(PlanLoadError) as exc_info:
            yaml_load_text("!!python/object/apply:os.system ['echo pwned']\n", source="unsafe.yaml")
        assert "could not determine a constructor" in str(exc_info.value)


class TestDuplicateKeyRuleIsScopedToThePlanBoundary:
    """No process-wide PyYAML patch: every other YAML reader is untouched."""

    def test_plain_safe_load_still_collapses_duplicates(self):
        """The canary. A monkey-patched SafeLoader/SafeConstructor would refuse
        here too, silently re-aiming wiki frontmatter, standing-commitment
        declarations, decision options and the harness's workflow reads at a
        rule they never asked for."""
        assert yaml.safe_load("a: 1\na: 2\n") == {"a": 2}
        assert yaml.load("a: 1\na: 2\n", Loader=yaml.SafeLoader) == {"a": 2}

    def test_the_loader_registers_nothing_on_pyyaml(self):
        """`add_constructor`/`add_resolver` copy the base's registry into the
        subclass. Nothing does, so the subclass still SHARES SafeLoader's —
        proof the strictness lives in an overridden method, not a registration."""
        assert "yaml_constructors" not in PlanYamlLoader.__dict__
        assert PlanYamlLoader.yaml_constructors is yaml.SafeLoader.yaml_constructors
        assert PlanYamlLoader.yaml_implicit_resolvers is yaml.SafeLoader.yaml_implicit_resolvers


class TestAnchorsAliasesAndMergeKeys:
    """Refused at the tool input (package 4, fix round 1): each level of nested aliases multiplies
    the value, so a few hundred bytes expand past the container's memory. Refused when composed,
    before anything is built."""

    @pytest.mark.parametrize("text", [
        "a: &x 1\n",
        "a: &x 1\nb: *x\n",
        "base: &b\n  a: 1\nuse:\n  <<: *b\n  b: 2\n",
        "use:\n  <<: {a: 1}\n",
        "one: &o\n  a: 1\ntwo: &t\n  a: 2\nuse:\n  <<: [*o, *t]\n",
    ], ids=["anchor", "alias", "merge", "inline-merge", "merge-list"])
    def test_each_is_refused_with_its_line(self, text):
        with pytest.raises(PlanLoadError, match="anchors, aliases and merge keys") as exc_info:
            yaml_load_text(text, source="s.yaml")
        assert "line" in str(exc_info.value)

    def test_a_quoted_merge_key_is_not_the_merge_key(self):
        """`'<<'` is ordinary data; only the bare `<<` is structure."""
        assert yaml_load_text("u:\n  '<<': 9\n", source="s.yaml")["u"] == {"<<": 9}

    def test_a_duplicate_is_still_refused_below_the_top_level(self):
        with pytest.raises(PlanLoadError, match="duplicate key 'a'"):
            yaml_load_text("base:\n  a: 1\n  a: 2\n", source="s.yaml")
