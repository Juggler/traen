from traen.analytics.threshold_state import config
from traen.analytics.threshold_state.models import CandidateSourceType


def test_source_tier_strictly_ordered():
    order = [
        CandidateSourceType.LAB_TEST,
        CandidateSourceType.PROTOCOL_TEST,
        CandidateSourceType.RACE_DERIVED,
        CandidateSourceType.WORKOUT_DERIVED,
        CandidateSourceType.SUBMAX_MODEL,
        CandidateSourceType.VENDOR_ESTIMATE,
        CandidateSourceType.MANUAL_ENTRY,
    ]
    for a, b in zip(order, order[1:]):
        assert config.SOURCE_TIER[a] < config.SOURCE_TIER[b]


def test_staleness_bands_increasing():
    for anchor_id, bands in config.STALENESS_BANDS.items():
        nums = [b for b in bands if b is not None]
        assert nums == sorted(nums), f"{anchor_id}: bands not increasing"


def test_disagreement_bands_ordered():
    assert config.DISAGREEMENT_BANDS_PERCENT["mild"] < config.DISAGREEMENT_BANDS_PERCENT["moderate"]
    assert config.DISAGREEMENT_BANDS_BPM["mild"] < config.DISAGREEMENT_BANDS_BPM["moderate"]

