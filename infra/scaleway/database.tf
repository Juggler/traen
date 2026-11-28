# Managed PostgreSQL 17 (ARCH-004).
#
# Roles: `traen_owner` is Scaleway's admin user (CREATEROLE + CREATEDB, never superuser
# or BYPASSRLS) — it owns the schema and runs migrations. `traen_app` (NOBYPASSRLS,
# the runtime role) and `claude_readonly` (SELECT-only) are created by SQL as
# traen_owner (scripts/infra/bootstrap_db.py), exactly as the 2026-10-02 trial validated; so is
# the `traen` database itself — created by traen_owner, it is owned by traen_owner,
# which the PG15+ public-schema rules need for migrations.

resource "random_password" "db" {
  for_each = toset(["traen_owner", "traen_app", "claude_readonly"])

  length           = 32
  special          = true
  override_special = "-_"
  min_upper        = 2
  min_lower        = 2
  min_numeric      = 2
  min_special      = 1
}

resource "scaleway_rdb_instance" "traen" {
  name          = "traen-db"
  node_type     = var.db_node_type
  engine        = var.db_engine
  is_ha_cluster = false

  user_name = "traen_owner"
  password  = random_password.db["traen_owner"].result

  volume_type        = "sbs_5k"
  volume_size_in_gb  = var.db_volume_gb
  encryption_at_rest = true

  disable_backup            = false
  backup_schedule_frequency = 6  # hours
  backup_schedule_retention = 14 # days

  # Two endpoints. The public one, through Scaleway's load balancer, serves the Jobs (and
  # the app until var.app_database_endpoint names `private`); it must stay declared, or
  # the private endpoint would be the instance's only one. The private one sits on the
  # database's Private Network (network.tf) with an IPAM address, the app's short path.
  # Adding it creates an endpoint beside the public one; the instance is not replaced.
  # Slow-query logging off (the owner's yes, 2026-11-21): a logged slow statement carries its
  # parameter values in full, and Scaleway does not let log_parameter_max_length be set, so item
  # text could reach the database log. The setting is hot; no restart. Reverse: remove this map
  # (the engine default is 5000 ms).
  settings = {
    log_min_duration_statement = "-1"
  }

  load_balancer {}

  private_network {
    pn_id       = scaleway_vpc_private_network.db.id
    enable_ipam = true
  }

  tags = ["traen", "m002"]

  lifecycle {
    prevent_destroy = true
  }
}

# Open to all addresses on purpose: Serverless Jobs have no fixed egress IP and cannot
# join a Private Network, so an allowlist would lock the Jobs out. TLS and the
# generated passwords gate access (SEC-007, residual risk). The ACL filters the public
# endpoint only (Scaleway applies it at the load balancer); the private endpoint is
# reachable from this project's VPC alone (network.tf).
resource "scaleway_rdb_acl" "traen" {
  instance_id = scaleway_rdb_instance.traen.id

  acl_rules {
    ip          = "0.0.0.0/0"
    description = "Jobs have no fixed egress IP; TLS + passwords gate access (m002 SEC-007)"
  }
}

# IPAM's record of the database's address on traen-db: the private host's stand-in in the
# plan that adds the endpoint. The provider plans a newly added private_network block's
# `ip` and `port` as null, not unknown, and a URL cannot be formatted from null. This read
# names the network and the instance, so in that plan it is deferred to the apply, after
# the endpoint exists, and the URL is "known after apply".
data "scaleway_ipam_ip" "db_private" {
  private_network_id = scaleway_vpc_private_network.db.id
  type               = "ipv4"

  resource {
    type = "rdb_instance"
    id   = scaleway_rdb_instance.traen.id
  }
}

locals {
  # Each endpoint's address. With IPAM the private endpoint reports its address as `ip` and
  # its port as 5432. Once the endpoint is in the state, its own `ip` and `port` win, and
  # coalesce never reads past a known first value: a later plan that changes the instance
  # (and so defers the IPAM read) still renders the private URL known and unchanged, where an
  # unknown would plan its secret version's replacement, which the plan guard refuses.
  db_endpoints = {
    public = {
      host = scaleway_rdb_instance.traen.load_balancer[0].ip
      port = scaleway_rdb_instance.traen.load_balancer[0].port
    }
    private = {
      host = coalesce(scaleway_rdb_instance.traen.private_network[0].ip, data.scaleway_ipam_ip.db_private.address)
      port = coalesce(scaleway_rdb_instance.traen.private_network[0].port, 5432)
    }
  }

  # Each generated URL: whose login, which database, which endpoint. PRIVATE_APP_DATABASE_URL
  # is the runtime role on the private endpoint, for the app container only (secrets.tf, WP20).
  db_url_targets = {
    DATABASE_URL             = { role = "traen_owner", database = "traen", endpoint = "public" }
    APP_DATABASE_URL         = { role = "traen_app", database = "traen", endpoint = "public" }
    CLAUDE_READONLY_URL      = { role = "claude_readonly", database = "traen", endpoint = "public" }
    PRIVATE_APP_DATABASE_URL = { role = "traen_app", database = "traen", endpoint = "private" }
  }
}

# The server offers TLS but cannot be made to refuse a plaintext connection (Scaleway
# exposes no pg_hba or TLS setting), so every client requires it: sslmode=require, and
# channel_binding=require binds the SCRAM login to that TLS session, so a relaying
# man-in-the-middle cannot authenticate either (SEC-007). The private URL requires the
# same: it reaches the same server and certificate as the public one, and the app's boot
# probe logs `tls=True` for each endpoint (traen/app/db_probe.py).
# A changed format replaces these versions, which the plan guard refuses: forget the old
# ones with a `removed` block first, then create the new revision (TASK-005, D-004).
resource "scaleway_secret_version" "db_url" {
  for_each = toset(keys(local.db_url_targets))

  secret_id   = scaleway_secret.db_url[each.key].id
  description = "Generated by Terraform"
  data = format(
    "postgresql+psycopg://%s:%s@%s:%d/%s?sslmode=require&channel_binding=require",
    local.db_url_targets[each.key].role,
    random_password.db[local.db_url_targets[each.key].role].result,
    local.db_endpoints[local.db_url_targets[each.key].endpoint].host,
    local.db_endpoints[local.db_url_targets[each.key].endpoint].port,
    local.db_url_targets[each.key].database,
  )
}
