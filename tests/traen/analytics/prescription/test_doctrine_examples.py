"""Every doctrine example session classifies compatibly (session stimulus W1a).

The prescription analysis must compute a class the compatibility table accepts for each
example's ``workout_type``, on a clean resolution (the rows: ``doctrine_examples.py``).
"""

from __future__ import annotations

import pytest

from tests.traen.analytics.prescription.builders import session
from tests.traen.analytics.prescription.doctrine_examples import EXAMPLES, PROFILE
from traen.analytics.prescription import analyse_session


@pytest.mark.parametrize(("name", "sport", "workout_type", "steps"), EXAMPLES, ids=[e[0] for e in EXAMPLES])
def test_every_doctrine_example_classifies_compatibly(name, sport, workout_type, steps):
    analysis = analyse_session(session(sport, workout_type, *steps), PROFILE, {})
    assert analysis is not None
    assert analysis.resolution == "clean", (name, analysis.reason)
    assert analysis.check == "compatible", (name, analysis.computed_class, analysis.reason)


def test_the_examples_cover_every_checkable_type():
    """Every checkable workout type of every sport has at least one doctrine example."""
    from traen.schemas.plan_vocabulary import WORKOUT_TYPE_TABLE

    covered = {(sport, wt) for _, sport, wt, _ in EXAMPLES}
    checkable = {
        (sport, wt) for sport, rows in WORKOUT_TYPE_TABLE.items() for wt, row in rows.items() if row.compatible
    }
    assert checkable - covered == set()
