import enum
from typing import Literal


class SportType(str, enum.Enum):
    RUN = "run"
    BIKE = "bike"
    SWIM = "swim"
    STRENGTH = "strength"
    OTHER = "other"


#: A ``SportType`` value as a schema, a tool parameter, a planned session and a standing
#: commitment spell it: one vocabulary, so they compare with no translation table.
SportName = Literal["run", "bike", "swim", "strength", "other"]

#: The three sports with thresholds and zones, as the plan and every tool name them
#: (``traen.analytics.threshold_state.vocabulary`` maps them to ``AnchorSport``).
SportWord = Literal["bike", "run", "swim"]

#: How hard the hardest part of a session was, as the athlete says (``session_reports.effort_label``, D308).
#: Each speaks for that part alone, at its own length and in the state they were in, never for every best
#: effort of the recording. ``all_out``: nothing was left, so it is what they could do there. ``race`` (one
#: not raced to empty) and ``hard``: they could do at least that. ``normal``: at least that too, and too far
#: under a maximum to say anything of one. A reserve of 0 minutes says ``all_out`` in any of them. The words
#: are the owner's, a heuristic: no source tested them.
EffortLabel = Literal["all_out", "race", "hard", "normal"]


class HrSource(str, enum.Enum):
    """Where an activity's heart-rate stream came from, read from the FIT's
    ``device_info`` messages and its ``file_id`` creator.

    Wrist optical HR is well behaved at low intensity and degrades exactly where
    a threshold test is measured — vigorous effort with arm movement, where
    cadence lock and dropouts are common. So an LTHR derived from a wrist trace
    is not evidence, and this is the field that says which one we have.

    ``PAIRED_SENSOR`` is earned two ways: a ``device_info`` announcing an
    external HR sensor, or an app-authored file (creator zwift and kin) that
    carries HR at all — the creator is a computer/tablet with no onboard HR
    sensor, so its stream can only have come from an externally paired device
    (owner ruling 2026-08-20; ``classify_hr_source`` carries the boundary).

    ``PAIRED_SENSOR`` deliberately does not say "chest strap". A paired optical
    armband (Polar OH1/Verity) is external and validates far better than a watch,
    but the FIT cannot reliably tell an armband from a strap — naming it a strap
    would be a claim the data does not support — and on an app-authored file a
    watch broadcasting its own wrist reading arrives as "external" too.
    ``UNKNOWN`` means exactly that and must never be read as a negative.
    """

    PAIRED_SENSOR = "paired_sensor"
    WRIST_OPTICAL = "wrist_optical"
    UNKNOWN = "unknown"


class LoadBasis(str, enum.Enum):
    """Which model produced ``ActivityResult.load_score`` — the column that
    replaced the ``estimated_load`` boolean (agent-data-pipeline audit §2.4,
    2026-09-03). That flag was true for hrTSS, for pace-derived load and for the
    duration fallback alike, so it was true on every run and said nothing.

    The transformer sets the member for the branch it actually took, and every
    member names an input, never a quality: ``POWER`` is NP (or average power)
    over FTP, ``HR`` an HR TRIMP normalised to one hour at the sport's LTHR = 100
    (Banister's on an observed HRmax, else today's LTHR variant: ``HrLoadModel``, stored
    beside it), ``PACE`` a
    run's speed over threshold speed (grade-adjusted speed when Garmin sent one),
    ``POWER_CURVE`` is NP over the FTP the athlete's power curve settled for that day once a
    later all-out effort was known (WORKLOG D311), in place of whatever scored the ride before,
    while the manual rungs are ``RPE`` (an RPE estimate, Friel's table), ``PLANNED``
    (the linked planned session's estimate, frozen at log time) and ``EXPLICIT`` (a
    load the athlete or coach stated). ``DURATION`` is a flat per-hour constant: every
    swim, by rule (``traen/swim_load.py``), and any other session with nothing
    measured; a reader should weigh that share of a window's load accordingly.
    ``CSS`` is retired: a swim's speed over critical swim speed, the rule before
    WORKLOG D146. No transform writes it; stored rows hold it until re-derived.

    NULL on the column is a fourth kind of statement — "not derived yet": rows
    transformed before the column existed. It is never guessed at from the old
    boolean (which could not tell hr from pace from duration); ``traen db
    retransform`` is the one way history gets a basis.
    """

    POWER = "power"
    POWER_CURVE = "power_curve"
    HR = "hr"
    PACE = "pace"
    CSS = "css"
    RPE = "rpe"
    PLANNED = "planned"
    EXPLICIT = "explicit"
    DURATION = "duration"


class HrLoadModel(str, enum.Enum):
    """Which HR formula produced an activity's HR-based load (session stimulus W3f,
    decision D6) — ``ActivityResult.hr_load_model``, set whenever the row carries an HR
    figure: a run's ``hr_load_score``, or a ride's ``load_score`` on the ``hr`` basis.

    Every model is a TRIMP of Banister's form (``a·x·e^(b·x)`` per second over the
    heart-rate reserve fraction ``x``) normalised so one hour at the sport's LTHR scores
    100, on the scale of power TSS. Only the two HRmax models are Banister's TRIMP as
    published; they differ from the variant in the reserve's top and in the weighting:

    - ``TRIMP_HRMAX_MEN`` / ``TRIMP_HRMAX_WOMEN`` — the published convention
      (GoldenCheetah's TRIMP(100), Elevate's and intervals.icu's HRSS): ``x`` runs from
      resting HR to the athlete's directly observed HRmax for the sport (the threshold
      pipeline's HR-max anchor), weighted 0.64·e^(1.92x) for men and 0.86·e^(1.67x) for
      women (Morton, Fitz-Clarke & Banister 1990). The transform reads the weighting
      from the athlete's recorded sex (``athletes.sex``, set by ``traen athlete set-sex``;
      the season plan's profile until the MCP pivot's D2): ``Female`` takes the women's;
      a male athlete, or one with none recorded, the men's. That one read and one
      comparison are gap 14's scope amendment of 2026-10-02, held by the harness's
      ``life-stage-boundary`` guard: a load formula's input, never a trigger for
      questions or inferences.
    - ``TRIMP_LTHR`` — today's variant, kept where no observed HRmax exists: LTHR in
      HRmax's place and the men's weighting for everyone. No published source describes
      it; it is named so a reader can tell it from the convention. It is NOT
      TrainingPeaks' hrTSS, which is a lookup of time in LTHR zones.

    NULL: no HR figure on the row, or a row transformed before W3f
    (``traen db retransform`` fills it).
    """

    TRIMP_HRMAX_MEN = "trimp_hrmax_men"
    TRIMP_HRMAX_WOMEN = "trimp_hrmax_women"
    TRIMP_LTHR = "trimp_lthr"


#: The key every per-basis breakdown (`training_load`, `week_review`, the dose
#: coverage) files a NULL `load_basis` under. Deliberately not an enum member:
#: the transformer can never write it — it is the absence of a derivation, and
#: the readers say "retransform pending" beside it.
LOAD_BASIS_NOT_DERIVED = "not_derived"


def load_basis_key(basis: "LoadBasis | None") -> str:
    """The reporting key for a stored basis: its value, or ``not_derived``."""
    return basis.value if basis is not None else LOAD_BASIS_NOT_DERIVED


# CompletionStatus retired (execution-report v2): completed/partial/modified/
# missed classification is derived at read time by traen.analytics.execution,
# never stored per activity row.


class ShoeType(str, enum.Enum):
    """The kind of a running shoe (WP45; science pre-review "Must change 1", E-S48: a convention, not a finding).

    Six types the rules may pick and ``OTHER``, which is never picked. Which run wants which type, and what
    stands in when the athlete owns none, is ``traen.shoes.rules``, and so is each type's one line
    (``SHOE_TYPE_LINES``). Stored as text with a CHECK (``ck_shoe_type``, migration ``c4e8a2f6b913``) that lists
    these values.
    """

    RACE = "race"
    TRACK_SPIKES = "track_spikes"
    TEMPO = "tempo"
    DAILY = "daily"
    MAX_CUSHION = "max_cushion"
    TRAIL = "trail"
    OTHER = "other"
