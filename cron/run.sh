#!/bin/sh
# One slot of traen's scheduled work, each run by its Scaleway Job (infra/scaleway/jobs.tf):
# `mirror-sync` runs `sh /app/cron/run.sh sync` every 8 hours, `evening-push` runs
# `sh /app/cron/run.sh evening` at 20:00 Copenhagen time. A slot this script has no case
# for exits 64.
#
#   sync — the 8-hourly mirror pull, then `traen doctor`, whose CRITICAL findings
#   (a dead feed, a stalled pull) make the slot exit non-zero: a red here always
#   means something a human must fix.
#   evening — the push for a check-in on Today still unanswered: `traen notify remind`,
#   whose --help says when it exits non-zero (traen/notifications/evening.py).
#
# `timeout` stands in for step-level timeouts: SIGTERM at the cap, -k adds a
# SIGKILL grace so a hung step cannot outlive its slot. The Job's own timeout
# outlasts the whole slot (every cap and grace summed), and the slot ends well
# inside its 8-hour cadence; the `job-schedule-lockstep` harness check holds both.
#
# A red slot is the Job run's non-zero exit: Cockpit's failed-run alert mails the
# owner (infra/scaleway/cockpit.tf).
set -u

slot="${1:?usage: run.sh sync|evening}"

# The PROCESS zone (traen.timezone.local_zone): the fallback calendar for an
# athlete with no stored `athletes.timezone`, and "today" on the paths that run
# before any athlete scope is entered. An athlete who HAS set a zone
# (`traen athlete set-timezone`, audit 2.14) gets their own calendar inside the
# run, resolved per scope — this export does not override it.
export TZ=Europe/Copenhagen

case "$slot" in
  sync)
    timeout -k 60 900 traen sync --all
    sync_rc=$?
    # Completeness check: a green sync that pulled nothing is how one athlete's
    # feed went four weeks unnoticed — doctor reddens the slot on CRITICAL only
    # (an athlete merely skipping a planned session is a warn, and does not).
    timeout -k 30 300 traen doctor --all
    doctor_rc=$?
    # The side-by-side check of Garmin's Personal API against what the sync stored, for each
    # athlete who saved a key (WORKLOG D219): a JSON report per athlete in this run's log. It
    # writes nothing and its exit code is left out of the slot's, so it never reddens the slot.
    timeout -k 30 600 traen garmin compare --all
    [ "$sync_rc" -eq 0 ] && [ "$doctor_rc" -eq 0 ]
    exit $?
    ;;
  evening)
    timeout -k 30 300 traen notify remind --all
    exit $?
    ;;
  *)
    echo "run.sh: unknown slot '$slot'" >&2
    exit 64
    ;;
esac
