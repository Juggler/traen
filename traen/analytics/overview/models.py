"""The overview's boundary shapes: how deep each section reaches, and the result."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class OverviewDepth(BaseModel):
    """How far back each windowed section reaches.

    The overview renders at the deepest rung of :data:`DEPTH_LADDER` that fits the
    character budget, so the whole-history tables (years, quarters, threshold
    evidence, yearly curves) never shrink — only the windows below do, newest data
    kept first.
    """

    model_config = ConfigDict(frozen=True)

    recent_days: int = Field(42, description="Session-by-session list and the daily table.")
    weeks: int = Field(52, description="Rows of the weekly volume/load table.")
    months: int = Field(36, description="Rows of the monthly volume/load and wellness tables.")
    key_months: int = Field(12, description="Months of key sessions listed before the recent window.")
    detail_chars: int = Field(140, description="Longest interval/strength summary kept per session.")
    scoring_table: bool = Field(
        True, description="Section 4 prints its per-quarter scoring table (else the fixed yardstick alone)."
    )
    intensity_hr: bool = Field(True, description="Section 7 prints its HR-zone table, which is not on one yardstick.")


#: Deepest first. Each rung trims the windowed sections; nothing else changes.
DEPTH_LADDER: tuple[OverviewDepth, ...] = (
    OverviewDepth(),
    OverviewDepth(recent_days=42, weeks=40, months=30, key_months=9, detail_chars=120),
    OverviewDepth(recent_days=42, weeks=30, months=24, key_months=6, detail_chars=110),
    OverviewDepth(recent_days=35, weeks=30, months=24, key_months=6, detail_chars=100),
    OverviewDepth(recent_days=28, weeks=26, months=24, key_months=6, detail_chars=90),
    OverviewDepth(recent_days=21, weeks=20, months=18, key_months=3, detail_chars=80),
    OverviewDepth(recent_days=14, weeks=16, months=12, key_months=3, detail_chars=60),
    OverviewDepth(recent_days=10, weeks=12, months=12, key_months=3, detail_chars=50),
)


class OverviewSection(BaseModel):
    key: str
    title: str
    body: str

    def render(self) -> str:
        return f"## {self.title}\n{self.body.rstrip()}\n"


class AthleteOverview(BaseModel):
    """One athlete's overview: a header and its sections, rendered in order."""

    header: str
    sections: list[OverviewSection]
    depth: OverviewDepth

    def render(self) -> str:
        parts = [self.header.rstrip() + "\n"] if self.header else []
        parts.extend(section.render() for section in self.sections)
        return "\n".join(parts)
