"""Pull the athlete's Garmin data now: the dashboard's refresh button, as a tool.

``sync_now`` runs the pull ``POST /api/sync`` runs (``traen/app/rest.py``), and the
scheduled sync too: ``traen.garmin.service.sync_current_athlete`` with the athlete's
stored Garmin token, for the athlete the call is scoped to. That pull holds the athlete's
pull lock and reads what arrived; this module only words the result. What the route
answers with an HTTP status (no Garmin connection, a Garmin error, an unusable credential
vault, a pull already running), the tool answers with a refusal the caller can relay. The
answer names what arrived: each new activity by its durable key, the wellness days
fetched, and the activities whose transform failed.
"""

from __future__ import annotations

from typing import Annotated

from pydantic import Field

from traen.app.tools.entry import athlete_scope
from traen.garmin.service import MAX_REPULL_DAYS
from traen.refusal import Refused


class SyncRefused(Refused):
    """The pull could not run: Garmin is not connected, Garmin refused, the vault is unusable,
    or another pull for the athlete is still running."""

    code = "SYNC_REFUSED"


# Wraps `sync_current_athlete` exactly as `POST /api/sync` does: GarminNotOnboarded (409
# there), GarminAuthError (502), VaultError (503) and PullAlreadyRunning (423) each become a
# refusal here, worded for the athlete's own Claude. Without `days` the pull is the
# incremental one: activities listed back `sync_listing_lookback_days`, skipping what is
# stored, and wellness since the last completed sync (and back to a recent day an endpoint
# failed on, `WELLNESS_GAP_RETRY_DAYS`). With it, every window reaches `days` back.
#
# The pull runs while the caller waits: some 15-30 Garmin calls incremental, five more per
# recent failed day, and five more per day of `days`. A client that gives up first leaves it
# running here (the handler waits out its thread), so a retry or a second call in the same
# turn meets the athlete's pull lock, which `sync_current_athlete` holds, and is refused
# rather than started beside the first.
def sync_now(
    days: Annotated[
        int | None,
        Field(
            ge=1,
            le=MAX_REPULL_DAYS,
            description="Re-pull this many days, wellness included (slower). Omit for the usual pull.",
        ),
    ] = None,
) -> dict:
    """Pull the athlete's Garmin data now: new activities and the latest wellness. Returns
    each new activity by activity_key, the wellness days fetched and any activity whose
    transform failed. Use it when a session the athlete just did is missing; it can take a
    minute. A refusal says why nothing could be pulled."""
    from traen.garmin.service import GarminAuthError, GarminNotOnboarded, PullAlreadyRunning, sync_current_athlete
    from traen.garmin.vault import VaultError

    with athlete_scope():
        try:
            stats = sync_current_athlete(days=days)
        except PullAlreadyRunning as exc:
            raise SyncRefused(
                "sync refused: a pull for this athlete is already running. Wait a minute, then "
                "recent_activities lists what it brought"
            ) from exc
        except GarminNotOnboarded as exc:
            raise SyncRefused(f"sync refused: Garmin is not connected for this athlete ({exc})") from exc
        except GarminAuthError as exc:
            raise SyncRefused(f"sync refused: Garmin sync failed: {exc}") from exc
        except VaultError as exc:
            raise SyncRefused(f"sync refused: credential vault unavailable: {exc}") from exc
    arrived = stats["arrived"]

    out: dict = {
        "new_activities": arrived["new_activities"],
        "wellness_days": stats["wellness_days"],
        "wellness_observations": stats["wellness_observed"],
        "transform_failed": stats["transform_failed"],
    }
    if arrived["not_transformed"] is not None:
        out["not_transformed"] = arrived["not_transformed"]
    if stats.get("fit_failures"):
        out["fit_failures"] = stats["fit_failures"]
    # Keyed on the RAW rows the pull stored, not on the results: a new activity whose
    # transform failed did reach Garmin, and is named under `not_transformed`. Keyed on
    # results, the answer told Claude to wait for an upload beside the activity that had
    # arrived (bug hunt BH-90).
    if not arrived["new_raws"]:
        out["note"] = (
            "nothing new on Garmin: an activity reaches Garmin Connect only once the watch has "
            "uploaded it, which can lag the session by minutes"
        )
    return out
