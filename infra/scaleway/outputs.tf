output "registry_endpoint" {
  description = "Push target for the deploy pipeline: <endpoint>/app:<sha>."
  value       = scaleway_registry_namespace.traen.endpoint
}

output "container_namespace_id" {
  value = scaleway_container_namespace.traen.id
}

output "app_container_id" {
  value = scaleway_container.app.id
}

output "app_public_endpoint" {
  description = "The container's own hostname: the target of traen.org's apex CNAME (ARCH-018)."
  value       = scaleway_container.app.public_endpoint
}

output "job_definition_ids" {
  description = "Job name (mirror-sync, migrate) -> job definition id, for the deploy pipeline and one-off operator runs."
  value = merge(
    { for name, job in scaleway_job_definition.routine : name => job.id },
    { migrate = scaleway_job_definition.migrate.id },
  )
}

output "db_instance_id" {
  value = scaleway_rdb_instance.traen.id
}

output "db_endpoint" {
  description = "host:port of the public endpoint, which the Jobs use (not a secret; the credentials are)."
  value       = "${local.db_endpoints.public.host}:${local.db_endpoints.public.port}"
}

output "db_private_endpoint" {
  description = "host:port of the private endpoint on the database's Private Network, which only the app container reaches (network.tf)."
  value       = "${local.db_endpoints.private.host}:${local.db_endpoints.private.port}"
}

output "alert_catalog" {
  description = "Every preconfigured alert as family / product / name — to check what alert_products selects."
  value = sort(distinct([
    for alert in data.scaleway_cockpit_preconfigured_alert.all.alerts :
    "${alert.product_family} / ${alert.product_name} / ${alert.display_name}"
  ]))
}
