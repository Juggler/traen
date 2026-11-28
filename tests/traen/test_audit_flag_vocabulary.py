"""The audit's flag vocabulary is exactly what its sections raise (issue #357).

``FlagCode`` is the one registry: ``AuditFlag.code`` is that type, so a section that raises
a code missing there fails at construction. This pins the other direction — no code in the
vocabulary that no section raises. (The week audit's acceptance counting, which this file
also held, went with the week audit in the 2026-10 cleanup.)
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import get_args

import traen.analytics.audit as audit_package
from traen.analytics.audit.models import FlagCode

# ── the vocabulary ───────────────────────────────────────────────────────────

#: The two codes that are NOT flags: they replayed the athlete's own declared hours
#: (the availability section, gone since WP29 step 6c), so a coach could never settle
#: one as a judgment, and neither may come back as one.
CONSTRAINT_CODES = {"AVAILABILITY_EXCEEDED", "SPORT_UNAVAILABLE"}


def test_the_flag_vocabulary_is_exactly_what_the_sections_raise():
    raised: set[str] = set()
    for path in Path(audit_package.__file__).parent.glob("*.py"):
        raised |= set(re.findall(r'code="([A-Z_0-9]+)"', path.read_text(encoding="utf-8")))
    assert raised - CONSTRAINT_CODES == set(get_args(FlagCode))
    assert not CONSTRAINT_CODES & set(get_args(FlagCode))
