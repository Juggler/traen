"""The threshold anchors' names at the tool boundary, at the bottom of the stack.

The map to the pipeline's ``AnchorId``, and the rule the names follow, are
``traen.analytics.threshold_state.vocabulary``'s, whose import fails when the two differ. The list
lives here so a boundary schema (a plan item's threshold measure) can take the names every tool
speaks: a schema may not import analytics.
"""

from __future__ import annotations

from typing import Literal

#: Every anchor as the tools name it, by sport in the pipeline's order.
AnchorName = Literal[
    "ftp", "critical_power", "w_prime", "lthr_bike", "hr_max_bike", "lt1_power",
    "threshold_pace", "critical_speed", "d_prime", "lthr_run", "hr_max_run", "lt1_pace",
    "css", "lt1_pace_swim",
]
