# The app: one always-warm Serverless Container (ARCH-002).
#
# min_scale = max_scale = 1 is required, not just parity: an OAuth authorization code is
# spent once in the process that issued it (traen/app/mcp/oauth.py), so a second instance
# could redeem one twice. The swim parses' in-process registry
# (traen/interactions/swim_jobs.py) is safe across instances, at the price of a rare
# duplicate parse. The image is owned by the deploy pipeline (checks.yml), so Terraform
# ignores it after creation.

resource "scaleway_container_namespace" "traen" {
  name        = "traen"
  description = "traen app (m002)"
}

locals {
  # Plain settings, given to the app AND every Job (ARCH-005).
  plain_env = merge(
    {
      AUTH_MODE    = "oauth"
      TZ           = "Europe/Copenhagen"
      APP_BASE_URL = var.app_base_url
    },
    # Meta's route: the meta-relay Worker (meta_relay.tf, m002 D-014), when one is set.
    { for name, value in { META_BASE_URL = var.meta_base_url } : name => value if value != "" },
  )
}

resource "scaleway_container" "app" {
  name         = "traen-app" # 4-34 characters: scw refuses a shorter name filter
  description  = "traen serve (m002 ARCH-002)"
  namespace_id = scaleway_container_namespace.traen.id
  image        = var.app_image
  port         = 8080
  protocol     = "http1"
  privacy      = "public"

  https_connections_only = true

  cpu_limit          = var.container_cpu_mvcpu
  memory_limit_bytes = var.container_memory_mb * 1000000
  min_scale          = 1
  max_scale          = 1
  timeout            = 3600 # seconds: a synchronous Garmin pull (POST /api/sync, sync_now) and /mcp's GET stream run long

  # The app's VPC network (network.tf, WP20): its path to the database's private endpoint.
  # Internet traffic keeps its public path. Joining redeploys the container in place.
  private_network_id = scaleway_vpc_private_network.app.id

  environment_variables = local.plain_env
  # Its own secrets only (secrets.tf, `runtime_secrets.app`).
  secret_environment_variables = {
    for variable, source in local.app_secret_sources :
    variable => base64decode(data.scaleway_secret_version.runtime[source].data)
  }

  # GET /me is DB-free liveness (200 with {"email": null}). Cold boot pays
  # the Python import floor, hence the generous startup allowance.
  startup_probe {
    http {
      path = "/me"
    }
    failure_threshold = 30
    interval          = "10s"
    timeout           = "5s"
  }

  liveness_probe {
    http {
      path = "/me"
    }
    failure_threshold = 3
    interval          = "30s"
    timeout           = "5s"
  }

  tags = ["traen", "m002"]

  lifecycle {
    ignore_changes = [image]
  }
}

# The apex traen.org (ARCH-018), whose Cloudflare CNAME points at the container's own
# hostname: Scaleway validates that record before it issues the Let's Encrypt certificate.
resource "scaleway_container_domain" "app" {
  container_id = scaleway_container.app.id
  hostname     = var.app_hostname
}
