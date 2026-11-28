"""Tests for `traen db` maintenance commands: retransform.

(`db export-slim` — the FIT-stripped SQLite R2 copy — was retired in step 2c;
Postgres is the store now.)
"""
from tests.traen.activity_fixtures import add_activity
from traen.db.context import DEFAULT_ATHLETE_ID, use_athlete
from traen.db.models import ActivityResult, RawActivity
from traen.db.session import get_engine, session_scope
from traen.enums import SportType


def test_mark_unprocessed_since_filters_by_start_date(tmp_path):
    from datetime import date, datetime, timezone

    from traen.commands.db import mark_unprocessed

    with use_athlete(DEFAULT_ATHLETE_ID):
        engine = get_engine()
        with session_scope(engine) as s:
            for pid, started in (("1", datetime(2026, 1, 5, tzinfo=timezone.utc)),
                                 ("2", datetime(2026, 7, 1, tzinfo=timezone.utc))):
                add_activity(s, started, key=pid, raw_data={"activityId": pid})

        with session_scope(engine) as s:
            n = mark_unprocessed(s, since=date(2026, 6, 1))
            assert n == 1
            flags = {r.provider_activity_id: r.processed for r in s.query(RawActivity)}
            assert flags == {"1": True, "2": False}

        with session_scope(engine) as s:
            assert mark_unprocessed(s, since=None) == 2  # --all marks everything


def test_since_is_the_athletes_day_not_the_utc_day():
    """`--since <declaration date>` must catch the whole of that athlete-local
    day (audit §2.1/§2.14). A 00:30 Copenhagen session on 1 June is 22:30 UTC on
    31 May: a UTC-midnight cutoff left it flagged processed, so the retransform
    skipped it and it kept its pre-declaration anchors."""
    import zoneinfo
    from datetime import date, datetime, timezone

    from traen.commands.db import mark_unprocessed
    from traen.timezone import use_athlete_zone

    with use_athlete(DEFAULT_ATHLETE_ID):
        engine = get_engine()
        with session_scope(engine) as s:
            for pid, started in (
                ("night", datetime(2026, 5, 31, 22, 30, tzinfo=timezone.utc)),  # 00:30 local, 1 June
                ("before", datetime(2026, 5, 31, 20, 30, tzinfo=timezone.utc)),  # 22:30 local, 31 May
            ):
                add_activity(s, started, key=pid, raw_data={"activityId": pid})

        with use_athlete_zone(zoneinfo.ZoneInfo("Europe/Copenhagen")), session_scope(engine) as s:
            assert mark_unprocessed(s, since=date(2026, 6, 1)) == 1
            flags = {r.provider_activity_id: r.processed for r in s.query(RawActivity)}
            assert flags == {"night": False, "before": True}

        # The UTC calendar is the negative control: it flags neither.
        with use_athlete_zone(timezone.utc), session_scope(engine) as s:
            assert mark_unprocessed(s, since=date(2026, 6, 1)) == 0


def test_retransform_requires_exactly_one_scope_flag():
    from typer.testing import CliRunner

    from traen.cli import app

    result = CliRunner().invoke(app, ["db", "retransform"])
    assert result.exit_code == 2
    result = CliRunner().invoke(
        app,
        ["db", "retransform", "--all-history", "--since", "2026-01-01", "--athlete", "x"],
    )
    assert result.exit_code == 2
    result = CliRunner().invoke(app, ["db", "retransform", "--all-history"])
    assert result.exit_code == 2


def test_retransform_targets_only_requested_athlete(monkeypatch):
    from sqlalchemy import select
    from typer.testing import CliRunner

    from traen.cli import app
    from traen.db.context import use_athlete
    from traen.db.session import open_session
    from traen.db.tenancy import provision_user
    from traen.sync.service import SyncService

    athlete_a = provision_user("a@example.com")
    athlete_b = provision_user("b@example.com")
    for athlete_id, key in ((athlete_a, "a"), (athlete_b, "b")):
        with use_athlete(athlete_id), open_session() as session:
            session.add(
                RawActivity(
                    provider="garmin",
                    provider_activity_id=key,
                    raw_data={"activityId": key},
                    generated_by="sync",
                    processed=True,
                )
            )

    monkeypatch.setattr(SyncService, "retransform", lambda self: {"transformed": 1, "transform_failed": 0})
    result = CliRunner().invoke(
        app,
        ["db", "retransform", "--all-history", "--athlete", "a@example.com"],
    )
    assert result.exit_code == 0, result.output
    with use_athlete(athlete_a), open_session() as session:
        assert session.execute(select(RawActivity.processed)).scalar_one() is False
    with use_athlete(athlete_b), open_session() as session:
        assert session.execute(select(RawActivity.processed)).scalar_one() is True


# ── --sport: the scoped recalculation ────────────────────────────────────────

_SUBJECT = "scoped@example.com"


def _seed_one_of_each() -> dict:
    """A stored run, a stored swim and a logged swim of one athlete, each on an old score."""
    import datetime as dt

    from traen.db.context import use_athlete
    from traen.db.session import open_session
    from traen.db.tenancy import provision_user
    from traen.enums import LoadBasis
    from traen.schemas.manual_activity import ManualActivityLog

    athlete_id = provision_user(_SUBJECT)
    day = dt.date(2026, 7, 8)
    logged = ManualActivityLog(sport="swim", title="Pool", date=dt.date(2026, 3, 2), duration_minutes=40, source="mcp")
    rows = (
        ("run", SportType.RUN, "garmin", {"activityId": "run", "activityType": {"typeKey": "running"},
                                           "startTimeGMT": f"{day} 06:00:00", "duration": 3000.0, "distance": 9000.0}),
        ("swim", SportType.SWIM, "garmin", {"activityId": "swim", "activityType": {"typeKey": "lap_swimming"},
                                             "startTimeGMT": f"{day} 12:00:00", "duration": 2700.0,
                                             "elapsedDuration": 3600.0, "distance": 2000.0}),
        ("man_swim", SportType.SWIM, "manual", logged.model_dump(mode="json")),
    )
    ids = {}
    with use_athlete(athlete_id), open_session() as s:
        for key, sport, provider, payload in rows:
            started = dt.datetime.combine(logged.date if key == "man_swim" else day, dt.time(6), tzinfo=dt.UTC)
            ids[key] = add_activity(s, started, sport=sport, minutes=45, key=key, provider=provider, raw_data=payload,
                                    data_tier="full", load_score=12.3, load_basis=LoadBasis.CSS).raw_activity_id
    return {"athlete_id": athlete_id, **ids}


def _row_of(seeded: dict, key: str) -> dict:
    """Every stored column of one raw's result: a re-derived row is re-minted, id included."""
    from sqlalchemy import select

    from traen.db.context import use_athlete
    from traen.db.session import open_session

    table = ActivityResult.__table__
    with use_athlete(seeded["athlete_id"]), open_session() as s:
        row = s.execute(select(table).where(table.c.raw_activity_id == seeded[key])).mappings().one()
        return dict(row)


def _retransform(*args: str):
    from typer.testing import CliRunner

    from traen.cli import app

    return CliRunner().invoke(app, ["db", "retransform", "--athlete", _SUBJECT, *args])


def test_retransform_sport_re_derives_that_sport_and_leaves_a_run_byte_identical():
    from traen.swim_load import swim_load

    seeded = _seed_one_of_each()
    run_before, swim_before = _row_of(seeded, "run"), _row_of(seeded, "swim")
    result = _retransform("--all-history", "--sport", "swim")
    assert result.exit_code == 0, result.output
    assert "marked 2" in result.output and "retransformed 2 ok" in result.output
    assert _row_of(seeded, "run") == run_before
    swim = _row_of(seeded, "swim")
    assert swim["id"] != swim_before["id"] and swim["load_score"] == swim_load(3600.0)
    assert _row_of(seeded, "man_swim")["load_score"] == swim_load(40 * 60.0)


def test_retransform_sport_combines_with_since():
    seeded = _seed_one_of_each()
    run_before, older = _row_of(seeded, "run"), _row_of(seeded, "man_swim")
    result = _retransform("--since", "2026-07-01", "--sport", "swim")
    assert result.exit_code == 0, result.output
    assert "marked 1" in result.output and "retransformed 1 ok" in result.output
    assert _row_of(seeded, "run") == run_before and _row_of(seeded, "man_swim") == older


def test_a_run_already_queued_is_transformed_by_the_real_run_and_counted_by_the_dry_run():
    """The run transforms what it marked plus what was queued, and the dry run says the same."""
    import json

    from sqlalchemy import update

    from traen.db.context import use_athlete
    from traen.db.session import open_session

    seeded = _seed_one_of_each()
    scoped = json.loads(_retransform("--all-history", "--sport", "swim", "--dry-run").stdout)
    assert next(iter(scoped.values()))["raws_in_scope"] == 2

    with use_athlete(seeded["athlete_id"]), open_session() as s:
        s.execute(update(RawActivity).where(RawActivity.id == seeded["run"]).values(processed=False))
    run_before = _row_of(seeded, "run")
    report = next(iter(json.loads(_retransform("--all-history", "--sport", "swim", "--dry-run").stdout).values()))
    assert (report["raws_in_scope"], report["sport"]) == (3, "swim")
    assert _row_of(seeded, "run") == run_before  # a dry run writes nothing
    result = _retransform("--all-history", "--sport", "swim")
    assert "marked 2" in result.output and "retransformed 3 ok" in result.output
    assert _row_of(seeded, "run")["id"] != run_before["id"]


def test_the_dry_run_of_one_sport_re_derives_no_other_sport():
    import json

    _seed_one_of_each()
    out = _retransform("--all-history", "--sport", "swim", "--dry-run", "--detail")
    assert out.exit_code == 0, out.output
    report = next(iter(json.loads(out.stdout).values()))
    assert {change["sport"] for change in report["changes"]} == {"swim"}
    run = next(p for p in report["per_sport"] if p["sport"] == "run")
    assert run["load_before"] == run["load_after"] == 12.3


def test_retransform_refuses_an_unknown_sport_and_a_sport_without_a_scope():
    assert _retransform("--all-history", "--sport", "rowing").exit_code == 2
    assert _retransform("--sport", "swim").exit_code == 2
