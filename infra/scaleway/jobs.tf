# traen's scheduled work: one Serverless Job per cron/run.sh slot (ARCH-003). Since the
# routine Jobs went (2026-10-28) two slots: `sync`, the hourly Garmin mirror pull (WORKLOG D286),
# then `traen doctor`; and `evening`, the 20:00 push for an unanswered check-in (WORKLOG D216), on
# Copenhagen's wall clock, which the platform's cron keeps across daylight saving.
#
# THE SLOT TABLE — held by the `job-schedule-lockstep` harness check against
# cron/run.sh's slots and the jobs watch (scripts/ci/jobs_watch.py). Edit a row only
# together with those.
#
# Each timeout holds its WHOLE slot's worst case in cron/run.sh — every `timeout` and its
# SIGKILL grace summed — so run.sh's own kill always lands before the platform's stop, and
# that worst case ends inside the slot's cron cadence. The check recomputes both:
#   sync     7h30m  > 1,290 s  (pull 960 + doctor 330), under its 1 h cadence
#   evening  10m    >   330 s  (remind 330), under its 24 h cadence
# The sync's timeout stays far above its slot: an operator's one-off command runs in-region as a
# contextual run of mirror-sync, on this timeout (one ran 2 h 13 min on 2026-12-11), while a
# scheduled run ends at run.sh's own caps.
#
# Retries are 0: a retry repeats a deterministic failure (a doctor CRITICAL) in full, and
# the next fire, an hour on, pulls whatever a failed one missed; a missed evening is one
# reminder the athlete does not get.
locals {
  scheduled_jobs = {
    "mirror-sync"  = { slot = "sync", schedule = "20 * * * *", timezone = "UTC", timeout = "7h30m", retries = 0 }
    "evening-push" = { slot = "evening", schedule = "0 20 * * *", timezone = "Europe/Copenhagen", timeout = "10m", retries = 0 }
  }

  job_cpu_mvcpu         = 1000
  job_memory_mb         = 1024 # the sync imports the same Python stack as the app
  job_local_storage_mib = 2000
}

# The address and the description keep their routine-era wording: renaming the address
# would replace mirror-sync, and a new description would update it in place.
resource "scaleway_job_definition" "routine" {
  for_each = local.scheduled_jobs

  name                   = each.key
  description            = "traen routine slot '${each.value.slot}': sh /app/cron/run.sh ${each.value.slot} (m002 ARCH-003)"
  image_uri              = var.app_image
  startup_command        = ["sh", "/app/cron/run.sh", each.value.slot]
  cpu_limit              = local.job_cpu_mvcpu
  memory_limit           = local.job_memory_mb
  local_storage_capacity = local.job_local_storage_mib
  timeout                = each.value.timeout
  env                    = local.plain_env

  # traen's one scheduler (ARCH-011).
  cron {
    schedule = each.value.schedule
    timezone = each.value.timezone
  }

  # Its own secrets only (secrets.tf, a row of `runtime_secrets` per Job).
  dynamic "secret_reference" {
    for_each = toset(local.runtime_secrets[each.key])
    content {
      secret_id   = local.secret_ids[secret_reference.value]
      environment = secret_reference.value
    }
  }

  retry_policy {
    max_retries = each.value.retries
  }

  lifecycle {
    ignore_changes = [image_uri]
  }
}

# The deploy pipeline's migration gate (ARCH-007): point it at the new image, start it,
# wait, and roll nothing unless it succeeded. `db wait-idle` keeps a schema change from
# landing under a CLI sync in flight; coach upgrade takes Alembic to
# head (fail-closed). Also the vehicle for the one-off operator commands its secrets cover,
# as a contextual run with its own startup command (operations.md, "Scheduled work").
resource "scaleway_job_definition" "migrate" {
  name                   = "migrate"
  description            = "traen db wait-idle && traen coach upgrade (m002 ARCH-007)"
  image_uri              = var.app_image
  startup_command        = ["sh", "-c", "traen db wait-idle --max-minutes 50 && traen coach upgrade"]
  cpu_limit              = local.job_cpu_mvcpu
  memory_limit           = local.job_memory_mb
  local_storage_capacity = local.job_local_storage_mib
  timeout                = "1h"
  env                    = local.plain_env

  dynamic "secret_reference" {
    for_each = toset(local.runtime_secrets.migrate)
    content {
      secret_id   = local.secret_ids[secret_reference.value]
      environment = secret_reference.value
    }
  }

  retry_policy {
    max_retries = 0
  }

  lifecycle {
    ignore_changes = [image_uri]
  }
}
