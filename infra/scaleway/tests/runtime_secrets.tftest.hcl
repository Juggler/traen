# What each runtime receives, as Terraform evaluates the secret table (secrets.tf): run by the
# `terraform-valid` harness check as `terraform test`, on a mock Scaleway provider, so no
# credentials, no state and nothing created. The mock takes its schema from the provider the lock
# file pins. The `runtime-secrets` check reads the same files as text; this holds the plan's values.

# A plan reads no resource back, so the mock needs no values.
mock_provider "scaleway" {}

# alert_email has no default (CI reads it from a secret); every run plans with this one.
variables {
  alert_email = "alerts@example.invalid"
}

run "each_runtime_receives_its_row" {
  command = plan

  # The relay set, whatever the default: the app's whole row then reaches it.
  variables {
    meta_base_url = "https://meta-relay.example.invalid/v1"
  }

  assert {
    condition     = sort(keys(scaleway_container.app.secret_environment_variables)) == sort(local.runtime_secrets.app)
    error_message = "The app container's secret variables are not its row of runtime_secrets."
  }
  assert {
    condition = alltrue([
      for name, job in scaleway_job_definition.routine :
      sort([for ref in job.secret_reference : ref.environment]) == sort(local.runtime_secrets[name])
    ])
    error_message = "A scheduled Job's secret references are not its row of runtime_secrets."
  }
  assert {
    condition     = sort([for ref in scaleway_job_definition.migrate.secret_reference : ref.environment]) == sort(local.runtime_secrets.migrate)
    error_message = "The migrate Job's secret references are not its row of runtime_secrets."
  }
  # The app's database URLs, on the private endpoint by default: the runtime role's two URLs, never
  # the owner's.
  assert {
    condition     = toset(keys(data.scaleway_secret_version.runtime)) == setsubtract(setunion(local.runtime_secrets.app, ["PRIVATE_APP_DATABASE_URL"]), ["DB_PROBE_URL"])
    error_message = "The app reads other secrets than its row, its database URLs on the endpoint the setting names."
  }
}

run "the_relay_key_goes_with_the_relay" {
  command = plan

  variables {
    meta_base_url = ""
  }

  assert {
    condition     = !contains(keys(scaleway_container.app.secret_environment_variables), "META_RELAY_KEY")
    error_message = "The app receives META_RELAY_KEY with no relay to call."
  }
}

run "an_empty_alert_address_is_refused" {
  command = plan

  variables {
    alert_email = ""
  }

  expect_failures = [var.alert_email]
}
