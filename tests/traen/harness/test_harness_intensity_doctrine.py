"""The zone guard session stimulus W4a landed (decision D4).

``taught-zones-resolve``: every zone name the served authoring contract teaches resolves
in a zone set, and a zone table states canonical bounds. Green on the real tree and red on
the drift it exists for — planted in text, never in the served file.

(The sport skills it also read, and the two guards that held the block-design skill —
``no-served-generation-prompts`` and ``block-design-grades-cite-a-study`` — went with the
coaching content on 2026-10-29.)
"""

from __future__ import annotations

from pathlib import Path

from scripts.harness import served_text

ROOT = Path(__file__).resolve().parents[3]


def test_the_guard_is_green_on_the_real_tree():
    result = served_text.check_taught_zones_resolve()
    assert result.ok, result.detail


class TestTaughtZones:
    def test_a_row_with_other_bounds_fails(self):
        problems = served_text.taught_zone_problems("contract.md", "| Z3 | Tempo | 76–87% | sub |")
        assert len(problems) == 1 and problems[0].startswith("contract.md: row Z3 states 76–87%, not its canonical")
        assert not served_text.taught_zone_problems("contract.md", "| Z3 | Tempo | 75–90% | sub |")

    def test_a_structured_target_must_resolve_in_its_anchor_s_zone_set(self):
        bad = 'targets: { intensity: { zone: Z3, of: css } }'
        assert served_text.taught_zone_problems("contract.md", bad) == [
            "contract.md: `zone: Z3, of: css` is not in the ('swim', 'pace') zone set"
        ]
        good = '{"zone": "Z2-high", "of": "ftp"} and {zone: Threshold, of: css}'
        assert not served_text.taught_zone_problems("contract.md", good)

    def test_a_block_style_or_anchor_first_target_is_read_too(self):
        """Phase 2 review, P2-04: a YAML target across lines, or with `of` first, was never
        read, and the prose rule accepts Z3 (some sport holds it)."""
        block = "targets:\n  intensity:\n    zone: Z3\n    of: css\n"
        assert served_text.taught_zone_problems("contract.md", block) == [
            "contract.md: `zone: Z3, of: css` is not in the ('swim', 'pace') zone set"
        ]
        anchor_first = "targets: { intensity: { of: css, zone: Z3 } }"
        assert served_text.taught_zone_problems("contract.md", anchor_first) == [
            "contract.md: `zone: Z3, of: css` is not in the ('swim', 'pace') zone set"
        ]
        fine = "intensity:\n  zone: Endurance\n  of: css\n{of: ftp, zone: Z2-high}"
        assert not served_text.taught_zone_problems("contract.md", fine)
        # An offset is no `of:` key, and a field such as intensity_zone is no `zone:` key.
        assert not served_text.taught_zone_problems("contract.md", "zone: Z2\noffset: +5s/100m")
        assert not served_text.taught_zone_problems("contract.md", "intensity_zone: Z3, of: css")

    def test_a_prose_zone_needs_some_sport_to_hold_it(self):
        assert not served_text.taught_zone_problems("contract.md", "Z1-Z2 only (0-5% incidental Z3+)")
        assert served_text.taught_zone_problems("contract.md", "hold Z7") == [
            "contract.md: teaches zone 'Z7', which no sport's zone set holds"
        ]
