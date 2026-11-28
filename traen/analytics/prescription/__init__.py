"""The prescription analysis (session stimulus W1a): what a planned session prescribes —
its expected stimulus under the app's conventions — and whether its declared
``workout_type`` fits it. See :mod:`traen.analytics.prescription.analysis`."""

from traen.analytics.prescription.analysis import analyse_session
from traen.analytics.prescription.models import PrescriptionAnalysis, WorkSet

__all__ = ["PrescriptionAnalysis", "WorkSet", "analyse_session"]
