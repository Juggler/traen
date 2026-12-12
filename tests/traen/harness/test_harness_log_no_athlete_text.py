"""The ``log-no-athlete-text`` harness check: no logger call under ``traen/`` or ``scripts/`` passes the
athlete's text.

Each case plants one module under ``tmp_path``. The failing shapes are the two the check was written for,
as they were: the sync's warning for a Garmin activity without an id, which named the activity, and the
supersession's line, which quoted the self-report's title.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

from scripts.harness import architecture, gate


def _check(tmp_path: Path, source: str, rel: str = "traen/planted.py"):
    target = tmp_path / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(textwrap.dedent(source).lstrip(), encoding="utf-8")
    return architecture.check_log_no_athlete_text(tmp_path)


def test_the_shipped_tree_passes_and_the_gate_runs_it():
    result = architecture.check_log_no_athlete_text()
    assert result.ok, result.detail
    assert gate.CHECKS["log-no-athlete-text"].run is architecture.check_log_no_athlete_text


def test_the_fetch_warning_as_it_was_fails(tmp_path):
    result = _check(tmp_path, '''
        import logging

        logger = logging.getLogger(__name__)


        def upsert(raw_data):
            if not raw_data.get("activityId"):
                logger.warning("Skipping activity with missing activityId: %s", raw_data.get("activityName"))
    ''', rel="traen/sync/fetch.py")
    assert not result.ok
    assert "traen/sync/fetch.py:8 reads ['activityName']" in result.detail


def test_the_supersession_line_as_it_was_fails(tmp_path):
    result = _check(tmp_path, '''
        import structlog

        logger = structlog.get_logger(__name__)


        def retire(manual_raw, manual_act, garmin_key):
            logger.info(
                "superseded manual activity %s (%s) with synced activity %s",
                manual_raw.provider_activity_id, manual_act.title or manual_act.sport_type.value, garmin_key,
            )
    ''', rel="scripts/planted.py")
    assert not result.ok
    assert "scripts/planted.py:7 reads .title" in result.detail


def test_a_payload_subscript_and_a_prompt_in_a_keyword_fail(tmp_path):
    result = _check(tmp_path, '''
        import structlog


        def note(row, question):
            structlog.get_logger().warning("odd row", name=row["activityName"], asked=question.prompt)
    ''')
    assert not result.ok
    assert "reads ['activityName'], .prompt" in result.detail


def test_ids_counts_a_title_call_and_text_outside_a_logger_pass(tmp_path):
    result = _check(tmp_path, '''
        import structlog

        logger = structlog.get_logger(__name__)


        def report(activity, sport):
            logger.info("transformed %s", activity.id, sport=sport.title(), note="a constant of ours")
            return f"Logged: {activity.title}"
    ''')
    assert result.ok, result.detail


def test_a_bound_comment_body_an_email_and_a_garmin_place_fail(tmp_path):
    result = _check(tmp_path, '''
        import structlog

        logger = structlog.get_logger(__name__)


        def comment(row, user, payload):
            log = logger.bind(text=row.body)
            log.info("saved", who=user.email, where=payload.get("locationName"))
    ''')
    assert not result.ok
    assert "traen/planted.py:7 reads .body" in result.detail
    assert "traen/planted.py:8 reads .email, ['locationName']" in result.detail
