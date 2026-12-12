variable "project_id" {
  description = "The Scaleway project that holds every traen resource (ARCH-001)."
  type        = string
  default     = "8bbfed42-eb37-41d2-af07-db1b19f73542"
}

variable "region" {
  type    = string
  default = "fr-par"
}

variable "zone" {
  type    = string
  default = "fr-par-1"
}

# ── App and Job settings ──────────────────────────────────────────────────────

variable "app_image" {
  description = <<-EOT
    The image a resource is CREATED with. After creation the deploy pipeline owns the
    image (ignore_changes), so changing this variable later moves nothing.
  EOT
  type        = string
  # The first image, pushed by checks.yml's deploy-scaleway on 2026-10-03 (TASK-007).
  default = "rg.fr-par.scw.cloud/traen-8bbfed42/app:df39d604042f50ba196e60699821dcd75c9ff5a9"
}

variable "app_base_url" {
  description = "APP_BASE_URL for the app and the Jobs: the OAuth callback base and push-link base (ARCH-018)."
  type        = string
  default     = "https://traen.org"
}

variable "app_hostname" {
  description = <<-EOT
    The app's public name (ARCH-018): the apex, no subdomain. Cloudflare holds it as a
    DNS-only CNAME to the container's own hostname, flattened at the apex. app.traen.org,
    the old address, is gone (WORKLOG D106).
  EOT
  type        = string
  default     = "traen.org"
}

variable "meta_base_url" {
  description = <<-EOT
    META_BASE_URL for the app and the Jobs: the meta-relay Cloudflare Worker in front of
    Meta's Model API (infra/meta-relay/, m002 D-014). From Scaleway's network Meta withholds
    Muse Spark for hours at a time; the Worker places the calls from North America. Empty
    sends Meta calls straight to api.meta.ai and withholds the gate key.
  EOT
  type        = string
  default     = "https://meta-relay.luka-dalum.workers.dev/v1"
}

variable "container_cpu_mvcpu" {
  description = "ARCH-002: 1 vCPU."
  type        = number
  default     = 1000
}

variable "container_memory_mb" {
  description = "ARCH-002: 1 GB (Scaleway counts 1 MB as 1,000,000 bytes)."
  type        = number
  default     = 1024
}

variable "app_database_endpoint" {
  description = <<-EOT
    Which database endpoint the app container's APP_DATABASE_URL names (WP20): `public`,
    the load balancer the Jobs use, or `private`, the endpoint on the database's Private
    Network (network.tf). The other one becomes the container's DB_PROBE_URL, which the
    app times against its own once per boot. The Jobs always use `public`.
  EOT
  type        = string
  # Stage 2 of the staged cut-over (operations.md, "Data"): the first boot on the network
  # logged `role=probe network=private ok=True tls=True`. The way back is reverting this
  # line to "public".
  default = "private"

  validation {
    condition     = contains(["public", "private"], var.app_database_endpoint)
    error_message = "app_database_endpoint is public or private."
  }
}

variable "copied_secret_names" {
  description = <<-EOT
    The secrets whose values TASK-006 copied from Fly, unchanged. Add a name here
    first, then put its value in Secret Manager; secrets.tf says which runtime receives
    it. The database URLs are not in this list: Terraform generates those (database.tf).
  EOT
  type        = set(string)
  default = [
    "SESSION_SECRET",
    # The retired Garmin token freshener's; no runtime receives it (secrets.tf, WORKLOG D272).
    "FRESHENER_KEY",
    "GARMIN_VAULT_KEY",
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    # Meta's; no runtime receives it while no model ref names Meta (secrets.tf).
    "MODEL_API_KEY",
    "ANTHROPIC_API_KEY",
    # Kept on the owner's word (WORKLOG D24); no runtime receives it while no model ref
    # names OpenAI (secrets.tf).
    "OPENAI_API_KEY",
    "VAPID_PRIVATE_KEY",
    "VAPID_SUBJECT",
  ]
}

# ── Database ──────────────────────────────────────────────────────────────────

variable "db_node_type" {
  type    = string
  default = "DB-DEV-S"
}

variable "db_engine" {
  description = "Scaleway Managed PostgreSQL's newest major (the migration's rehearsal proved the step down from 18)."
  type        = string
  default     = "PostgreSQL-17"
}

variable "db_volume_gb" {
  description = "TASK-001 measured the database at 279 MB; 10 GB leaves ample headroom."
  type        = number
  default     = 10
}

# ── Alerts ────────────────────────────────────────────────────────────────────

variable "alert_email" {
  # No default: the address stays out of git. CI sets TF_VAR_alert_email from the `production`
  # environment's ALERT_EMAIL secret (infra.yml); an operator running tf.sh exports it.
  description = "Cockpit alert contact (the owner)."
  type        = string
  # Hides the address in a diagnostic, a failed validation's included; the resource reads it
  # through nonsensitive() (cockpit.tf), so marking it changes nothing in a plan.
  sensitive = true

  # Refuse an override that is not an address (an empty string, say) rather than clear the
  # contact.
  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$", var.alert_email))
    error_message = "alert_email is not an email address."
  }
}

variable "alert_products" {
  description = <<-EOT
    Preconfigured Cockpit alerts to enable, by product name (ARCH-010). The catalog
    (output alert_catalog, read 2026-10-03) has PostgreSQL's high CPU / storage /
    connections and Serverless Jobs' failed run / CPU / memory — and no Serverless
    Containers alert at all (DEV-003). Filter by product, not family: the "Serverless"
    family is Serverless SQL; the Jobs live under "Serverless Compute".
  EOT
  type        = list(string)
  default     = ["PostgreSQL", "Serverless Jobs"]
}
